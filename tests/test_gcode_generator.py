"""
Тесты для модуля gcode_generator.
"""
import pytest
from core.gcode_generator import (
    validate_gcode_params,
    write_tool_parking,
    write_tool_start,
    _build_drilling_gcode,
    _build_milling_gcode,
    _build_combined_gcode,
    _build_outline_only_gcode,
    _calc_multipass_offsets,
    _pick_outline_tool_num,
    emit_rapid_xy,
    emit_mill_xy,
    emit_plunge_z,
    emit_retract_z,
)
import io


class TestValidateGcodeParams:
    def test_valid_params(self):
        errors = validate_gcode_params(5.0, -2.5, 100, 500, 30)
        assert errors == []

    def test_negative_safe_z(self):
        errors = validate_gcode_params(-5.0, -2.5, 100, 500, 30)
        assert len(errors) > 0
        assert any("Безопасная Z" in e for e in errors)

    def test_positive_drill_z(self):
        errors = validate_gcode_params(5.0, 2.5, 100, 500, 30)
        assert len(errors) > 0
        assert any("Глубина сверления" in e for e in errors)

    def test_zero_feed_rate(self):
        errors = validate_gcode_params(5.0, -2.5, 0, 500, 30)
        assert len(errors) > 0
        assert any("Подача" in e for e in errors)

    def test_park_below_safe_z(self):
        errors = validate_gcode_params(10.0, -2.5, 100, 500, 2)
        assert len(errors) > 0
        assert any("Парковка Z" in e for e in errors)

    def test_mill_feed_validation(self):
        errors = validate_gcode_params(5.0, -2.5, 100, 500, 30, mill_feed=-10)
        assert len(errors) > 0
        assert any("Подача фрезы" in e for e in errors)

    def test_mill_feed_zero(self):
        errors = validate_gcode_params(5.0, -2.5, 100, 500, 30, mill_feed=0)
        assert len(errors) > 0

    def test_mill_feed_valid(self):
        errors = validate_gcode_params(5.0, -2.5, 100, 500, 30, mill_feed=50)
        assert errors == []


class TestBuildDrillingGcode:
    def test_build_valid(self):
        tools = {
            '1': {'diameter': 1.0, 'holes': [(0, 0), (10, 10)], 'visible': True},
        }
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_drilling_gcode(tools, "test.drl", params)
        assert errors == []
        assert gcode is not None
        assert "M03" in gcode
        assert "M30" in gcode

    def test_build_no_tools(self):
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_drilling_gcode(None, None, params)
        assert gcode is None
        assert len(errors) > 0

    def test_build_no_visible_tools(self):
        tools = {
            '1': {'diameter': 1.0, 'holes': [(0, 0)], 'visible': False},
        }
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_drilling_gcode(tools, "test.drl", params)
        assert gcode is None
        assert any("видим" in e.lower() for e in errors)

    def test_build_uses_extra_depth(self):
        """Pro-режим: extra_depth из per-tool params добавляется к глубине.

        global drill_z = -2.5, extra_depth = 1.0 → effective Z = -3.5.
        Сверло без extra_depth (или с 0) сверлит на стандартной -2.5.
        """
        tools = {
            '1': {'diameter': 1.0, 'holes': [(0, 0)], 'visible': True},
            '2': {'diameter': 3.0, 'holes': [(5, 5)], 'visible': True},
        }
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'rapid_rate': 500, 'park_z': 30,
        }
        # Для T2 задаём extra_depth=1.0 (как сверло 3 мм должно идти на 1 мм глубже).
        # Для T1 — без extra_depth (поведение fallback на 0).
        tool_params_dict = {
            '1': {'spindle_speed': 10000, 'feed_rate': 100, 'rapid_rate': 500,
                  'safe_z': 5.0, 'drill_z': -2.5, 'park_z': 30, 'extra_depth': 0.0},
            '2': {'spindle_speed': 15000, 'feed_rate': 200, 'rapid_rate': 500,
                  'safe_z': 5.0, 'drill_z': -2.5, 'park_z': 30, 'extra_depth': 1.0},
        }
        gcode, errors = _build_drilling_gcode(tools, "test.drl", params,
                                              tool_params_dict=tool_params_dict)
        assert errors == []

        # Разбиваем по T-меткам инструментов (T1, T2 — здесь tool_num совпадает с
        # номерами '1' и '2' из dict).
        # Для T1 (extra_depth=0) ожидаем G01 Z-2.50.
        # Для T2 (extra_depth=1.0) ожидаем G01 Z-3.50.
        t1_pos = gcode.find("T1 ")
        t2_pos = gcode.find("T2 ")
        assert t1_pos >= 0 and t2_pos > t1_pos, "Обе T-метки должны быть в выводе"
        t1_section = gcode[t1_pos:t2_pos]
        t2_section = gcode[t2_pos:]

        assert "G01 Z-2.50" in t1_section, (
            f"T1 (extra_depth=0) должен сверлить на -2.50:\n{t1_section}"
        )
        assert "G01 Z-2.50" not in t2_section, (
            f"T2 (extra_depth=1.0) НЕ должен использовать -2.50:\n{t2_section}"
        )
        assert "G01 Z-3.50" in t2_section, (
            f"T2 (extra_depth=1.0) должен сверлить на -3.50:\n{t2_section}"
        )

    def test_build_extra_depth_zero_equals_global(self):
        """extra_depth=0 (или отсутствует) — Z строго равен глобальному drill_z."""
        tools = {
            '1': {'diameter': 1.0, 'holes': [(0, 0)], 'visible': True},
        }
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'rapid_rate': 500, 'park_z': 30,
        }
        # tool_params_dict без extra_depth — эквивалент legacy-вызова.
        tool_params_dict = {
            '1': {'spindle_speed': 10000, 'feed_rate': 100, 'rapid_rate': 500,
                  'safe_z': 5.0, 'drill_z': -2.5, 'park_z': 30},
        }
        gcode, errors = _build_drilling_gcode(tools, "test.drl", params,
                                              tool_params_dict=tool_params_dict)
        assert errors == []
        assert "G01 Z-2.50" in gcode
        # Никаких других глубин в drilling-секции быть не должно.
        assert "G01 Z-3.50" not in gcode


class TestBuildMillingGcode:
    def test_build_valid(self):
        tools = {
            '1': {'diameter': 2.0, 'slots': [((0, 0), (10, 10))], 'visible': True},
        }
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'mill_feed': 50, 'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_milling_gcode(tools, "slots.drl", params)
        assert errors == []
        assert gcode is not None
        assert "Milling feed: 50" in gcode

    def test_build_no_tools(self):
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'mill_feed': 50, 'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_milling_gcode(None, None, params)
        assert gcode is None
        assert len(errors) > 0


class TestBuildCombinedGcode:
    def test_build_drilling_only(self):
        drilling = {
            '1': {'diameter': 1.0, 'holes': [(0, 0)], 'visible': True},
        }
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'mill_feed': 50, 'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_combined_gcode(drilling, "holes.drl", None, None, params)
        assert errors == []
        assert gcode is not None
        assert "DRILLING SECTION" in gcode

    def test_build_milling_only(self):
        milling = {
            '1': {'diameter': 2.0, 'slots': [((0, 0), (10, 10))], 'visible': True},
        }
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'mill_feed': 50, 'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_combined_gcode(None, None, milling, "slots.drl", params)
        assert errors == []
        assert "SLOT MILLING SECTION" in gcode

    def test_build_no_data(self):
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'mill_feed': 50, 'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_combined_gcode(None, None, None, None, params)
        assert gcode is None
        assert len(errors) > 0

    def test_build_all_hidden(self):
        drilling = {
            '1': {'diameter': 1.0, 'holes': [(0, 0)], 'visible': False},
        }
        milling = {
            '1': {'diameter': 2.0, 'slots': [((0, 0), (10, 10))], 'visible': False},
        }
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'mill_feed': 50, 'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_combined_gcode(drilling, "h.drl", milling, "s.drl", params)
        assert gcode is None
        assert any("видим" in e.lower() for e in errors)

    def test_build_combined(self):
        drilling = {
            '1': {'diameter': 1.0, 'holes': [(0, 0)], 'visible': True},
        }
        milling = {
            '1': {'diameter': 2.0, 'slots': [((0, 0), (10, 10))], 'visible': True},
        }
        params = {
            'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
            'mill_feed': 50, 'rapid_rate': 500, 'park_z': 30,
        }
        gcode, errors = _build_combined_gcode(drilling, "h.drl", milling, "s.drl", params)
        assert errors == []
        assert "DRILLING SECTION" in gcode
        assert "SLOT MILLING SECTION" in gcode


class TestWriteToolParking:
    def test_parking_output(self):
        buf = io.StringIO()
        write_tool_parking(buf, park_z=30.0, rapid_rate=500)
        output = buf.getvalue()
        assert "M05" in output
        assert "G00 Z30.00" in output
        assert "G00 X0 Y0" in output


class TestWriteToolStart:
    def test_tool_start_output(self):
        buf = io.StringIO()
        write_tool_start(buf, tool=1, diameter=1.5, count=10, unit="holes",
                         safe_z=5.0, rapid_rate=500)
        output = buf.getvalue()
        assert "T1" in output
        assert "D=1.50mm" in output
        assert "M00" in output
        assert "M03" in output
        assert "G00 Z5.00" in output

    def test_slots_unit(self):
        buf = io.StringIO()
        write_tool_start(buf, tool=2, diameter=2.0, count=5, unit="slots",
                         safe_z=10.0, rapid_rate=600)
        output = buf.getvalue()
        assert "slots" in output
        assert "D=2.00mm" in output


class TestCalcMultipassOffsets:
    def test_symmetric_center_first(self):
        # W=3, d=1, stepover=50% → step=0.5 → offsets: 0, +0.5, -0.5, +1.0, -1.0
        offsets = _calc_multipass_offsets(3.0, 1.0, 50)
        assert 0.0 in offsets
        assert len(offsets) == 5
        # симметричность: для каждого положительного есть отрицательное
        positives = sorted(o for o in offsets if o > 1e-9)
        negatives = sorted(abs(o) for o in offsets if o < -1e-9)
        assert positives == negatives

    def test_covers_full_width(self):
        # крайние проходы должны доходить до стенок слота
        slot_w, tool_d = 3.0, 1.0
        offsets = _calc_multipass_offsets(slot_w, tool_d, 50)
        max_offset = max(abs(o) for o in offsets)
        # крайний проход: центр на max_offset, край инструмента на max_offset + d/2 <= W/2
        assert max_offset + tool_d / 2 <= slot_w / 2 + 1e-9

    def test_single_pass_when_tool_fits(self):
        # фреза = ширина слота → один центральный проход
        offsets = _calc_multipass_offsets(2.0, 2.0, 50)
        assert offsets == [0.0]

    def test_stepover_zero_uses_fifty_percent(self):
        offsets_zero = _calc_multipass_offsets(3.0, 1.0, 0)
        offsets_fifty = _calc_multipass_offsets(3.0, 1.0, 50)
        assert offsets_zero == offsets_fifty

    def test_wall_touch_passes_added_when_stepover_too_large(self):
        # slot=1.0мм, tool=0.8мм: stepover-шаг (0.4) больше допустимого смещения (0.1)
        # → граничные проходы ±0.1 должны добавиться явно
        offsets = _calc_multipass_offsets(1.0, 0.8, 50)
        assert len(offsets) == 3
        assert 0.0 in offsets
        assert any(abs(o - 0.1) < 1e-9 for o in offsets)
        assert any(abs(o + 0.1) < 1e-9 for o in offsets)
        # Граничный проход касается стенки: 0.1 + 0.4 = 0.5 = slot_width/2
        max_offset = max(abs(o) for o in offsets)
        assert abs(max_offset + 0.8 / 2 - 1.0 / 2) < 1e-9

    # --- Защита от вырожденных входов (раньше зависало на этих) ---

    def test_zero_tool_diameter_returns_empty(self):
        """tool_diameter=0 ранее давал бесконечный цикл; должно быть []."""
        assert _calc_multipass_offsets(3.0, 0.0, 50) == []

    def test_negative_tool_diameter_returns_empty(self):
        assert _calc_multipass_offsets(3.0, -1.0, 50) == []

    def test_zero_slot_width_returns_empty(self):
        assert _calc_multipass_offsets(0.0, 1.0, 50) == []

    def test_negative_slot_width_returns_empty(self):
        assert _calc_multipass_offsets(-3.0, 1.0, 50) == []

    def test_tool_wider_than_slot_returns_empty(self):
        """Фреза шире слота — multi-pass невозможен."""
        assert _calc_multipass_offsets(1.0, 2.0, 50) == []

    def test_nan_inputs_return_empty(self):
        nan = float('nan')
        assert _calc_multipass_offsets(nan, 1.0, 50) == []
        assert _calc_multipass_offsets(3.0, nan, 50) == []

    def test_inf_inputs_return_empty(self):
        inf = float('inf')
        assert _calc_multipass_offsets(inf, 1.0, 50) == []
        assert _calc_multipass_offsets(3.0, inf, 50) == []

    def test_completes_under_max_iter_for_typical_params(self):
        """Типичный slot, типичная фреза → разумное число проходов, не упирается в MAX_ITER."""
        offsets = _calc_multipass_offsets(50.0, 1.0, 50)  # slot 50мм, фреза 1мм
        # Шаг 0.5; проходы 0, ±0.5, ±1.0, ... до края (24.5).
        # Должно быть около 99 проходов (центр + 49 пар), точно меньше MAX_ITER.
        assert 0 < len(offsets) < 200

    def test_multipass_skipped_when_offsets_empty(self):
        """_write_slot_passes не должен падать на пустых offsets."""
        from core.gcode_generator import _write_slot_passes
        buf = io.StringIO()
        # Пустой список offsets — раньше IndexError на passes[0]
        _write_slot_passes(buf, 0.0, 0.0, 10.0, 0.0, [],
                           drill_z=-2.0, safe_z=5.0,
                           eff_plunge=100, eff_retract=500,
                           eff_mill=50, rapid_rate=500)
        out = buf.getvalue()
        assert "Slot skipped" in out
        # Никаких реальных движений в G-code
        assert "G01 Z" not in out
        assert "G00 X" not in out

    def test_multipass_gcode_zigzag(self):
        # При multi_pass=True зигзаг: одно погружение и один подъём на весь слот
        slot_tools = {1: {'diameter': 3.0, 'slots': [((0.0, 0.0), (10.0, 0.0))],
                          'visible': True, 'var': None}}
        params = {'safe_z': 5.0, 'drill_z': -2.0, 'feed_rate': 100,
                  'mill_feed': 50, 'rapid_rate': 500, 'park_z': 30}
        t_params = {1: {'spindle_speed': 0, 'feed_rate': 100, 'mill_feed': 50,
                        'rapid_rate': 500, 'safe_z': 5.0, 'drill_z': -2.0,
                        'park_z': 30, 'multi_pass': True,
                        'slot_width': 3.0, 'diameter': 1.0, 'stepover': 50}}
        gcode, errors = _build_milling_gcode(slot_tools, "test.drl", params, t_params)
        assert errors == []
        # Зигзаг: только одно погружение на весь слот
        assert gcode.count("G01 Z-2.00") == 1
        # Только один подъём после слота (второй G00 Z5.00 — в write_tool_start)
        retract_lines = [l for l in gcode.splitlines() if "G00 Z5.00" in l]
        # write_tool_start даёт один G00 Z5.00, _write_slot_passes даёт ещё один
        assert len(retract_lines) == 2
        # Несколько проходов по XY
        xy_moves = [l for l in gcode.splitlines() if l.startswith("G01 X")]
        assert len(xy_moves) >= 3  # центр + минимум 2 боковых прохода


class TestEmitHelpers:
    """Тесты низкоуровневых хелперов вывода G-code."""

    def test_emit_rapid_xy_format(self):
        buf = io.StringIO()
        emit_rapid_xy(buf, 12.3456, -7.89, 500)
        assert buf.getvalue() == "G00 X12.346 Y-7.890 F500\n"

    def test_emit_mill_xy_format(self):
        buf = io.StringIO()
        emit_mill_xy(buf, 1.0, 2.0, 50.7)
        # Подача округляется до целого
        assert buf.getvalue() == "G01 X1.000 Y2.000 F51\n"

    def test_emit_plunge_z_format(self):
        buf = io.StringIO()
        emit_plunge_z(buf, -2.567, 100)
        assert buf.getvalue() == "G01 Z-2.57 F100\n"

    def test_emit_retract_z_format(self):
        buf = io.StringIO()
        emit_retract_z(buf, 5.0, 500)
        assert buf.getvalue() == "G00 Z5.00 F500\n"


class TestPickOutlineToolNum:
    """Тесты подбора свободного номера инструмента для секции обрезки контура."""

    def test_no_tools_returns_default(self):
        assert _pick_outline_tool_num() == 100
        assert _pick_outline_tool_num(None, None) == 100
        assert _pick_outline_tool_num({}, {}) == 100

    def test_uses_default_when_max_below(self):
        # Все инструменты ниже 100 — берём 100, чтобы контур был "выше"
        assert _pick_outline_tool_num({"1": {}, "2": {}, "10": {}}) == 100

    def test_max_plus_one_when_above_default(self):
        # Если уже есть T100 — берём 101
        assert _pick_outline_tool_num({"1": {}, "100": {}}) == 101
        # Несколько словарей — учитывает максимум среди всех
        assert _pick_outline_tool_num({"1": {}, "100": {}}, {"50": {}, "150": {}}) == 151

    def test_int_keys(self):
        # Ключи могут быть int (а не str)
        assert _pick_outline_tool_num({1: {}, 200: {}}) == 201

    def test_skips_non_numeric_keys(self):
        # Нечисловые ключи игнорируются, не валят функцию
        assert _pick_outline_tool_num({"abc": {}, "5": {}}) == 100
        assert _pick_outline_tool_num({"foo": {}}) == 100  # вернуть default


class TestOutlineToolNumIntegration:
    """Интеграционная проверка: T-номер контура не конфликтует с Excellon."""

    def _make_outline_segments(self):
        from core.gerber_parser import make_line
        return [
            make_line((0, 0), (10, 0)),
            make_line((10, 0), (10, 10)),
            make_line((10, 10), (0, 10)),
            make_line((0, 10), (0, 0)),
        ]

    def _outline_params(self):
        return {
            'tool_diameter': 2.0,
            'depth_per_pass': 1.0,
            'n_tabs': 0,
            'tab_width': 0,
            'tab_height': 0,
            'direction': 'CCW',
        }

    def _params(self):
        return {'safe_z': 5.0, 'drill_z': -1.0, 'feed_rate': 100,
                'mill_feed': 50, 'rapid_rate': 500, 'park_z': 30}

    def test_combined_picks_unique_when_t100_exists(self):
        """Если в Excellon есть T100, контур получает T101."""
        current_tools = {"100": {'diameter': 1.0, 'holes': [(0.0, 0.0)],
                                 'visible': True, 'var': None}}
        gcode, errors = _build_combined_gcode(
            current_tools, "holes.drl", None, None,
            self._params(), tool_params_dict=None,
            board_outline=self._make_outline_segments(),
            board_outline_filename="outline.gbr",
            outline_params=self._outline_params(),
        )
        assert errors == []
        # В выводе обе T-метки: T100 от сверления и T101 от контура
        assert "T100" in gcode
        assert "T101" in gcode

    def test_combined_default_100_when_no_conflict(self):
        """Если Excellon-инструменты ниже 100, контур получает T100."""
        current_tools = {"1": {'diameter': 1.0, 'holes': [(0.0, 0.0)],
                               'visible': True, 'var': None}}
        gcode, errors = _build_combined_gcode(
            current_tools, "holes.drl", None, None,
            self._params(), tool_params_dict=None,
            board_outline=self._make_outline_segments(),
            board_outline_filename="outline.gbr",
            outline_params=self._outline_params(),
        )
        assert errors == []
        assert "T100" in gcode

    def test_outline_only_avoids_loaded_tools(self):
        """Outline-only тоже учитывает уже загруженные dict'ы инструментов."""
        current_tools = {"100": {'diameter': 1.0, 'holes': [(0.0, 0.0)],
                                 'visible': True, 'var': None}}
        slot_tools = {"105": {'diameter': 2.0, 'slots': [((0.0, 0.0), (1.0, 0.0))],
                              'visible': True, 'var': None}}
        gcode, errors = _build_outline_only_gcode(
            self._make_outline_segments(), "outline.gbr",
            self._params(), self._outline_params(),
            current_tools=current_tools, slot_tools=slot_tools,
        )
        assert errors == []
        # T106 — следующий после max(100, 105)=105
        assert "T106" in gcode


class TestBacklashApproach:
    """Выборка люфта: последнее перемещение к каждой точке — в плюс по X и Y."""

    PARAMS = {'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
              'rapid_rate': 500, 'park_z': 30, 'mill_feed': 50}

    @staticmethod
    def _xy_moves(gcode):
        """Все G00/G01 с координатами XY, по порядку."""
        import re
        out = []
        for line in gcode.splitlines():
            m = re.match(r"G0[01] X(-?[\d.]+) Y(-?[\d.]+)", line)
            if m:
                out.append((float(m.group(1)), float(m.group(2))))
        return out

    @staticmethod
    def _plunge_points(gcode):
        """Точки XY, в которых начинается погружение по Z."""
        import re
        points, cur = [], None
        for line in gcode.splitlines():
            m = re.match(r"G0[01] X(-?[\d.]+) Y(-?[\d.]+)", line)
            if m:
                cur = (float(m.group(1)), float(m.group(2)))
            elif line.startswith("G01 Z") and cur is not None:
                points.append(cur)
        return points

    def _final_approaches(self, gcode):
        """(откуда, куда) для последнего перемещения перед каждым погружением."""
        import re
        result, prev, cur = [], None, None
        for line in gcode.splitlines():
            m = re.match(r"G0[01] X(-?[\d.]+) Y(-?[\d.]+)", line)
            if m:
                prev, cur = cur, (float(m.group(1)), float(m.group(2)))
            elif line.startswith("G01 Z") and cur is not None:
                result.append((prev, cur))
        return result

    HOLES = [(10, 10), (5, 20), (30, 15), (30, 2), (12, 2), (12, 40)]

    def _drill(self, backlash_comp):
        tools = {'1': {'diameter': 1.0, 'holes': list(self.HOLES), 'visible': True}}
        params = dict(self.PARAMS, backlash_comp=backlash_comp)
        gcode, errors = _build_drilling_gcode(tools, "t.drl", params)
        assert errors == []
        return gcode

    def test_off_is_unchanged(self):
        """Выключено — G-code ровно как без параметра вообще."""
        tools = {'1': {'diameter': 1.0, 'holes': list(self.HOLES), 'visible': True}}
        legacy, _ = _build_drilling_gcode(tools, "t.drl", dict(self.PARAMS))
        assert self._drill(False) == legacy
        assert "Backlash" not in legacy

    def test_every_final_approach_goes_plus_on_both_axes(self):
        gcode = self._drill(True)
        approaches = self._final_approaches(gcode)
        assert [to for _, to in approaches] == [(float(x), float(y)) for x, y in self.HOLES]
        for frm, to in approaches:
            assert frm is not None
            assert to[0] >= frm[0] - 1e-9 and to[1] >= frm[1] - 1e-9, (frm, to)

    def test_holes_are_drilled_at_the_same_places(self):
        """Перебег добавляет холостые ходы, но не трогает точки сверления."""
        assert self._plunge_points(self._drill(True)) == self._plunge_points(self._drill(False))

    def test_overshoot_only_on_the_axis_that_goes_minus(self):
        from core.gcode_generator import BACKLASH_OVERSHOOT_MM as d
        moves = self._xy_moves(self._drill(True))
        # (10,10) — первая точка после смены инструмента: перебег по обеим осям
        assert moves[0] == (10 - d, 10 - d)
        # (10,10) → (5,20): X в минус, Y в плюс — перебег только по X
        assert (5 - d, 20.0) in moves
        # (5,20) → (30,15): X в плюс, Y в минус — перебег только по Y
        assert (30.0, 15 - d) in moves
        # (30,2) → (12,2): Y не меняется — перебег только по X
        assert (12 - d, 2.0) in moves
        # (12,2) → (12,40): обе оси не в минус — без перебега
        i = moves.index((12.0, 40.0))
        assert moves[i - 1] == (12.0, 2.0)

    def test_header_names_the_mode(self):
        assert "; Backlash compensation" in self._drill(True)

    def test_slot_entry_is_approached_with_overshoot(self):
        from core.gcode_generator import BACKLASH_OVERSHOOT_MM as d
        slots = {'1': {'diameter': 1.0, 'visible': True,
                       'slots': [((20, 20), (30, 20)), ((25, 10), (15, 10))]}}
        params = dict(self.PARAMS, backlash_comp=True)
        gcode, errors = _build_milling_gcode(slots, "s.drl", params)
        assert errors == []
        moves = self._xy_moves(gcode)
        assert (20 - d, 20 - d) in moves
        assert (25 - d, 10 - d) in moves
        for frm, to in self._final_approaches(gcode):
            assert to[0] >= frm[0] - 1e-9 and to[1] >= frm[1] - 1e-9

    def test_combined_passes_the_flag_to_both_sections(self):
        from core.gcode_generator import BACKLASH_OVERSHOOT_MM as d
        tools = {'1': {'diameter': 1.0, 'holes': [(10, 10)], 'visible': True}}
        slots = {'2': {'diameter': 1.0, 'visible': True, 'slots': [((40, 40), (50, 40))]}}
        params = dict(self.PARAMS, backlash_comp=True)
        gcode, errors = _build_combined_gcode(tools, "t.drl", slots, "s.drl", params)
        assert errors == []
        moves = self._xy_moves(gcode)
        assert (10 - d, 10 - d) in moves and (40 - d, 40 - d) in moves


class TestBacklashParamPersistence:
    def test_default_is_off(self):
        from core.gcode_params import DEFAULT_PARAMS
        assert DEFAULT_PARAMS["backlash_comp"] is False

    def test_checkbox_round_trip(self, tmp_path):
        from core.gcode_params import GCodeParams

        class Var:
            def __init__(self, v=False):
                self.v = v

            def get(self):
                return self.v

            def set(self, v):
                self.v = v

        path = tmp_path / "gcode_params.json"
        p = GCodeParams()
        p.load(str(path))
        p.read_from_ui({"backlash_comp_var": Var(True)})
        p.save()

        q = GCodeParams()
        q.load(str(path))
        var = Var(False)
        q.apply_to_ui({"backlash_comp_var": var})
        assert var.get() is True


class TestBacklashOvershootValue:
    PARAMS = {'safe_z': 5.0, 'drill_z': -2.5, 'feed_rate': 100,
              'rapid_rate': 500, 'park_z': 30, 'mill_feed': 50}
    TOOLS = {'1': {'diameter': 1.0, 'holes': [(10, 10), (5, 20)], 'visible': True}}

    def test_overshoot_from_the_field_is_used(self):
        params = dict(self.PARAMS, backlash_comp=True, backlash_overshoot=0.5)
        gcode, errors = _build_drilling_gcode(self.TOOLS, "t.drl", params)
        assert errors == []
        assert "G00 X9.500 Y9.500" in gcode
        assert "G00 X4.500 Y20.000" in gcode
        assert "overshoot 0.500 mm" in gcode

    def test_non_positive_overshoot_is_refused_when_enabled(self):
        params = dict(self.PARAMS, backlash_comp=True, backlash_overshoot=0.0)
        gcode, errors = _build_drilling_gcode(self.TOOLS, "t.drl", params)
        assert gcode is None
        assert any("Перебег" in e for e in errors)

    def test_overshoot_is_ignored_when_disabled(self):
        params = dict(self.PARAMS, backlash_comp=False, backlash_overshoot=0.0)
        gcode, errors = _build_drilling_gcode(self.TOOLS, "t.drl", params)
        assert errors == []
        legacy, _ = _build_drilling_gcode(self.TOOLS, "t.drl", dict(self.PARAMS))
        assert gcode == legacy

    def test_overshoot_round_trip(self, tmp_path):
        from core.gcode_params import DEFAULT_PARAMS, GCodeParams

        class Entry:
            def __init__(self, text=""):
                self.text = text

            def get(self):
                return self.text

            def delete(self, *_):
                self.text = ""

            def insert(self, _, value):
                self.text = value

        assert DEFAULT_PARAMS["backlash_overshoot"] == 1.0
        path = tmp_path / "gcode_params.json"
        p = GCodeParams()
        p.load(str(path))
        p.read_from_ui({"backlash_overshoot_entry": Entry("0,6")})
        p.save()
        q = GCodeParams()
        q.load(str(path))
        entry = Entry()
        q.apply_to_ui({"backlash_overshoot_entry": entry})
        assert entry.get() == "0.6"
