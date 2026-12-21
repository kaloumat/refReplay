"""One replay clock across independent camera tracks."""
class Transport:
    def __init__(self):
        self.store = None
        self.tracks = []
        self.index = 0
        self.position = 0.
        self.live = True
        self.live_delay = 0.
        self.playing = False
        self.speed = 1.
        self._anchor_wall = self._anchor_media = 0.

    def attach(self, store, live=False, tracks=None, live_delay=0.):
        self.store, self.index = store, 0
        self.tracks = list(tracks) if tracks is not None else [store]
        self.position = store.timestamp(0) if len(store) else 0.
        self.live, self.playing = live, False
        self.live_delay = live_delay

    def bounds(self):
        available = [s for s in self.tracks if len(s)]
        if not available:
            return None
        return min(s.timestamp(0) for s in available), max(s.timestamp(len(s)-1) for s in available)

    def _map_position(self):
        self.index = self.store.nearest_index(self.position) if self.store is not None and len(self.store) else 0

    def switch_store(self, store, now):
        self.tick(now)
        self.store = store
        self._map_position()

    def seek(self, index):
        if self.store is None or not len(self.store):
            return
        self.live = self.playing = False
        self.index = max(0, min(index, len(self.store)-1))
        self.position = self.store.timestamp(self.index)

    def seek_time(self, position):
        bounds = self.bounds()
        if bounds is None:
            return
        self.live = self.playing = False
        self.position = max(bounds[0], min(position, bounds[1]))
        self._map_position()

    def _follow_live(self, bounds):
        if self.live and bounds is not None:
            self.position = max(bounds[0], bounds[1] - self.live_delay)
            self._map_position()

    def step(self, delta):
        self._follow_live(self.bounds())
        self.seek(self.index + delta)

    def pause(self, now):
        self.tick(now)
        self.live = self.playing = False

    def play(self, now):
        bounds = self.bounds()
        if bounds is None:
            return
        self._follow_live(bounds)
        self.live, self.playing = False, True
        self._anchor_wall, self._anchor_media = now, self.position

    def tick(self, now):
        bounds = self.bounds()
        if bounds is None:
            return 0
        if self.live:
            self._follow_live(bounds)
        elif self.playing:
            target = self._anchor_media + (now-self._anchor_wall)*self.speed
            self.position = max(bounds[0], min(target, bounds[1]))
            if target >= bounds[1] or target < bounds[0]:
                self.playing = False
            self._map_position()
        return self.index
