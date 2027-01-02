import json
import math
import queue
import threading
import time
from collections import deque
from datetime import datetime
from PIL import Image
from photo_adjust import adjust_photo


class PreviewCancelled(Exception):
    pass


def adjust_in_bands(image, values, check):
    result = Image.new('RGB', image.size)
    width, height = image.size
    for top in range(0, height, 64):
        check()
        bottom = min(height, top+64)
        padded_top, padded_bottom = max(0, top-16), min(height, bottom+16)
        band = image.crop((0, padded_top, width, padded_bottom))
        adjusted = adjust_photo(band, values)
        check()
        result.paste(adjusted.crop((0, top-padded_top, width, bottom-padded_top)), (0, top))
    check()
    return result


def render_preview(request, check=lambda: None, cache=None, metrics=None):
    start = time.perf_counter()
    image, values, viewport, geometry, coarse = request[:5]
    cw, ch = viewport
    scale, x, y = geometry
    iw, ih = image.size
    source = image
    ox = oy = 0
    reduction = 1
    check()
    active = any(abs(value) > .0001 for value in values.values())
    preparation_start = time.perf_counter()
    preparation_ms = adjustment_ms = 0.
    if active:
        halo, tile = 32, 256
        left = max(0, min(iw-1, math.floor((-x/scale-halo)/tile)*tile))
        top = max(0, min(ih-1, math.floor((-y/scale-halo)/tile)*tile))
        right = min(iw, max(left+1, math.ceil(((cw-x)/scale+halo)/tile)*tile))
        bottom = min(ih, max(top+1, math.ceil(((ch-y)/scale+halo)/tile)*tile))
        width, height = right-left, bottom-top
        edge_limit, pixel_limit = (512, 262144) if coarse else (1024, 786432)
        reduction = max(1, math.ceil(max(width, height)/edge_limit),
                        math.ceil(math.sqrt(width*height/pixel_limit)))
        while math.ceil(width/reduction)*math.ceil(height/reduction) > pixel_limit:
            reduction += 1
        region = (left, top, right, bottom)
        key = (region, reduction)
        if cache is not None and cache.get('image') is image and cache.get('key') == key:
            source = cache['source']
            if metrics is not None: metrics['source_cache_hit'] = True
        else:
            check()
            source = image.crop(region)
            check()
            if reduction > 1: source = source.reduce(reduction)
            check()
            if cache is not None:
                cache.clear()
                cache.update(image=image, key=key, source=source)
        ox, oy = left, top
    prepared = time.perf_counter()
    preparation_ms = (prepared-preparation_start)*1000
    if metrics is not None:
        metrics.update(preparation_ms=preparation_ms, processed_width=source.width,
                       processed_height=source.height, reduction=reduction)
    check()
    if active:
        source = adjust_in_bands(source, values, check)
    adjusted = time.perf_counter()
    adjustment_ms = (adjusted-prepared)*1000
    if metrics is not None: metrics['adjustment_ms'] = adjustment_ms
    check()
    inv = 1/(scale*reduction)
    matrix = (inv, 0, (-x/scale-ox)/reduction, 0, inv, (-y/scale-oy)/reduction)
    display = source.transform((cw, ch), Image.Transform.AFFINE, matrix,
                               resample=Image.Resampling.BILINEAR, fillcolor='#292929')
    check()
    finished = time.perf_counter()
    return display, dict(preparation_ms=preparation_ms,
        adjustment_ms=adjustment_ms, transform_ms=(finished-adjusted)*1000,
        worker_ms=(finished-start)*1000, quality='fast' if coarse else 'fine',
        processed_width=source.width, processed_height=source.height, reduction=reduction)


class PreviewWorker:
    def __init__(self):
        self.condition = threading.Condition()
        self.pending = None
        self.closed = False
        self.generation = 0
        self.sync_sequence = 0
        self.results = queue.Queue(maxsize=1)
        self.records = deque(maxlen=500)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _drop_pending(self):
        if self.pending is not None:
            token, request, submitted, row = self.pending
            row.update(status='cancelled_pending', request_to_end_ms=(time.perf_counter()-submitted)*1000)
            self.pending = None

    def invalidate(self):
        with self.condition:
            self.generation += 1
            self._drop_pending()

    def submit(self, request):
        with self.condition:
            if self.closed: return self.generation
            self._drop_pending()
            self.generation += 1
            token = self.generation
            image, values, viewport, geometry, coarse = request[:5]
            metadata = request[5] if len(request)>5 else {}
            now = time.perf_counter()
            row = dict(request_id=token, requested_at=datetime.now().isoformat(timespec='milliseconds'),
                started_at='', status='queued', trigger=metadata.get('trigger', ''),
                view_zoom=metadata.get('view_zoom', ''), render_kind=metadata.get('render_kind', 'adjusted_preview'), quality='fast' if coarse else 'fine',
                source_width=image.width, source_height=image.height,
                viewport_width=viewport[0], viewport_height=viewport[1],
                display_scale=geometry[0], offset_x=geometry[1], offset_y=geometry[2],
                values_json=json.dumps(values, ensure_ascii=False, sort_keys=True),
                queue_wait_ms='', preparation_ms='', adjustment_ms='', transform_ms='',
                worker_ms='', request_to_ready_ms='', request_to_end_ms='',
                tk_update_ms='', request_to_tk_ms='', input_to_tk_ms='',
                processed_width='', processed_height='', reduction='', source_cache_hit=False,
                error='', input_at=metadata.get('input_at'))
            self.records.append(row)
            self.pending = (token, request, now, row)
            self.condition.notify()
            return token

    def record_sync_frame(self, request, metrics, submitted):
        image,values,viewport,geometry,coarse=request[:5]
        metadata=request[5] if len(request)>5 else {}
        now=datetime.now().isoformat(timespec='milliseconds')
        with self.condition:
            self.sync_sequence+=1
            row=dict(request_id=-self.sync_sequence,requested_at=now,started_at=now,status='displayed',
                trigger=metadata.get('trigger',''),view_zoom=metadata.get('view_zoom',''),
                render_kind=metadata.get('render_kind','pan_cache_sync'),quality='fine',
                source_width=image.width,source_height=image.height,viewport_width=viewport[0],viewport_height=viewport[1],
                display_scale=geometry[0],offset_x=geometry[1],offset_y=geometry[2],
                values_json=json.dumps(values,ensure_ascii=False,sort_keys=True),queue_wait_ms=0.,
                preparation_ms='',adjustment_ms='',transform_ms='',worker_ms='',request_to_ready_ms='',
                request_to_end_ms=(time.perf_counter()-submitted)*1000,tk_update_ms='',request_to_tk_ms='',
                input_to_tk_ms='',processed_width='',processed_height='',reduction='',source_cache_hit=False,
                error='',input_at=None)
            row.update(metrics)
            self.records.append(row)

    def mark_displayed(self, token, update_ms, total_ms, finished):
        with self.condition:
            for row in reversed(self.records):
                if row['request_id']==token:
                    row.update(status='displayed', tk_update_ms=update_ms, request_to_tk_ms=total_ms)
                    if row['input_at'] is not None:
                        row['input_to_tk_ms'] = (finished-row['input_at'])*1000
                    return

    def mark_not_displayed(self, token, reason):
        with self.condition:
            for row in reversed(self.records):
                if row['request_id']==token and row['status']=='ready':
                    row['status']=reason
                    return

    def snapshot_metrics(self):
        with self.condition:
            return [{key: value for key, value in row.items() if key != 'input_at'} for row in self.records]

    def close(self):
        with self.condition:
            self.closed = True
            self._drop_pending()
            self.condition.notify()

    def _run(self):
        cache = {}
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending is not None)
                if self.closed: return
                token, request, submitted, row = self.pending
                self.pending = None
                started = time.perf_counter()
                row.update(status='running', started_at=datetime.now().isoformat(timespec='milliseconds'),
                           queue_wait_ms=(started-submitted)*1000)
            def check():
                if self.closed or token != self.generation: raise PreviewCancelled()
            partial = {}
            try:
                display, metrics = render_preview(request, check, cache, partial)
                check()
                finished = time.perf_counter()
                metrics['request_to_ready_ms'] = (finished-submitted)*1000
                with self.condition:
                    row.update(partial)
                    row.update(metrics)
                    row.update(status='ready', request_to_end_ms=(finished-submitted)*1000)
                    if self.closed or token != self.generation:
                        row['status']='discarded_result'
                        continue
                    try:
                        previous = self.results.get_nowait()
                        for old in reversed(self.records):
                            if old['request_id']==previous[0] and old['status']=='ready':
                                old['status']='superseded_ready'
                                break
                    except queue.Empty: pass
                    self.results.put_nowait((token, display, metrics, submitted, None))
            except PreviewCancelled:
                with self.condition:
                    row.update(partial)
                    row.update(status='cancelled_running', worker_ms=(time.perf_counter()-started)*1000,
                               request_to_end_ms=(time.perf_counter()-submitted)*1000)
            except Exception as error:
                with self.condition:
                    row.update(partial)
                    row.update(status='error', error=str(error), worker_ms=(time.perf_counter()-started)*1000,
                               request_to_end_ms=(time.perf_counter()-submitted)*1000)
                    if not self.closed and token==self.generation:
                        try: self.results.get_nowait()
                        except queue.Empty: pass
                        self.results.put_nowait((token, None, {}, submitted, str(error)))
