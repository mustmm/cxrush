from cxrush.engine.heartbeat import plan, summarize


def test_plan_reaches_duration_exactly():
    beats = plan(3600, speed=20, seed=1)
    assert beats
    assert beats[-1].final
    assert beats[-1].clip == 3600


def test_plan_respects_max_jump():
    for beat in plan(1800, speed=50, seed=2):
        assert beat.clip <= 1800


def test_speed_changes_wall_clock():
    fast = sum(b.sleep for b in plan(36000, speed=20, seed=3))
    slow = sum(b.sleep for b in plan(36000, speed=5, seed=3))
    assert fast < slow
    # 10 小时素材，20 倍速应在 60 分钟内跑完
    assert fast < 3600


def test_clip_is_monotonic():
    clips = [b.clip for b in plan(600, speed=8, seed=4)]
    assert clips == sorted(clips) and len(set(clips)) == len(clips)


def test_summarize_mentions_beats():
    assert "次心跳" in summarize(600, 8)
