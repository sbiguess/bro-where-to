from modules.hours import open_at, parse_opening_hours

MON, SAT, SUN = 0, 5, 6


def test_simple_daily_hours():
    assert open_at("09:00-18:00", MON, "10:00") is True
    assert open_at("09:00-18:00", MON, "19:00") is False
    assert open_at("09:00-18:00", MON, "17:30") is False   # closes before a 60 minute visit ends


def test_weekday_ranges_and_off_days():
    hours = "Mo-Sa 09:00-18:00; Su off"
    assert open_at(hours, SAT, "10:00") is True
    assert open_at(hours, SUN, "10:00") is False


def test_split_hours_and_overrides():
    assert open_at("Mo-Fr 09:00-13:00,14:00-18:00", MON, "13:30") is False
    assert open_at("Mo-Su 10:00-22:00; Sa 10:00-14:00", SAT, "16:00") is False


def test_24_7_and_overnight():
    assert open_at("24/7", SUN, "03:00") is True
    assert open_at("Mo-Su 18:00-02:00", MON, "23:00") is True
    assert open_at("Mo-Su 18:00-02:00", MON, "12:00") is False


def test_public_holiday_rules_are_ignored():
    assert open_at("Mo-Su 09:00-18:00; PH off", MON, "10:00") is True


def test_unknown_or_unsupported_is_none_and_never_blocks():
    assert open_at(None, MON, "10:00") is None
    assert open_at("Apr-Oct: Mo-Su 09:00-18:00", MON, "10:00") is None
    assert open_at("sunrise-sunset", MON, "10:00") is None
    assert open_at("by appointment", MON, "10:00") is None
    assert open_at("09:00-18:00", None, "10:00") is None
    assert parse_opening_hours("garbage ;;") is None
