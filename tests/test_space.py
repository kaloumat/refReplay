from judo_replay.space import Reading, WriteMeter, estimate, remaining_text


def test_measured_growth_per_writer_uses_rolling_window():
    meter = WriteMeter()
    meter.sample(0, 1000, 9999)
    assert meter.reading.bytes_per_second is None
    meter.sample(2, 3000, 8000)
    assert meter.reading.bytes_per_second == 1000
    for t in range(3, 33):
        meter.sample(t, 3000 + (t - 2) * 10, 8000)
    assert meter.reading.bytes_per_second == 10
    assert len(meter.history) == 31


def test_combined_estimate_deducts_reserve_once_and_handles_camera_loss():
    first = Reading(10.5, 800, 20)
    second = Reading(10, 900, 10)
    total = estimate([first, second], 11, 200)
    assert (total.free, total.bytes_per_second, total.seconds_left) == (800, 30, 20)
    assert estimate([first], 11, 200).seconds_left == 30
    assert estimate([first], 11, 900).seconds_left == 0
    assert estimate([first, None], 11, 200) is None
    assert estimate([first, Reading(11, 700, None)], 11, 200) is None
    assert estimate([first], 15, 200) is None
    assert estimate([], 11, 200) is None


def test_capacity_display_rounds_down():
    assert remaining_text(59) == "<1 min"
    assert remaining_text(3599) == "59 min"
    assert remaining_text(3661) == "1 h 01 min"
