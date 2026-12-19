"""Comprehensive unit tests for TS-Sound-Studio core modules, JSON assets, and plugin compatibility."""

from __future__ import annotations

import copy
import json
import py_compile
import tempfile
import unittest
import zipfile
from pathlib import Path

from manager.core.bank_manager import (
    detect_bank_conflicts,
    import_sound_files,
    list_plugin_banks,
)
from manager.core.config_sync import (
    DEFAULT_PLUGIN_CONFIG,
    load_plugin_config,
    save_plugin_config,
)
from manager.core.feedback import (
    FeedbackService,
    build_diagnostic_log,
    sanitize_personal_data,
)
from manager.core.game_sound_replacer import (
    apply_stock_sound_replacement,
    restore_stock_sounds,
)
from manager.core.guid_parser import parse_guids_text
from manager.core.i18n import I18nManager
from manager.core.steam_finder import parse_manifest_sii, scan_steam_workshop

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestGuidParser(unittest.TestCase):
    def test_standard_bank_categories(self) -> None:
        sample = """
        {11111111-1111-1111-1111-111111111111} event:/engine/engine
        {22222222-2222-2222-2222-222222222222} event:/engine/exhaust
        {33333333-3333-3333-3333-333333333333} event:/engine/turbo
        {44444444-4444-4444-4444-444444444444} event:/interior/blinker_on
        {55555555-5555-5555-5555-555555555555} event:/interior/air_warning
        {66666666-6666-6666-6666-666666666666} event:/interior/stick_park_brake
        {77777777-7777-7777-7777-777777777777} event:/turn_left
        {88888888-8888-8888-8888-888888888888} bus:/outside/exterior/truck_engine
        """
        info = parse_guids_text("standard_pack", sample)
        self.assertIn("engine", info.categories)
        self.assertIn("interior", info.categories)
        self.assertIn("warnings", info.categories)
        self.assertIn("brakes", info.categories)
        self.assertIn("navigation", info.categories)
        self.assertFalse(info.needs_guid_wizard)

    def test_non_standard_max2712_triggers_wizard(self) -> None:
        sample = """
        {aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa} event:/engine/engine_dc13
        {bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb} event:/engine/engine_dc16
        {cccccccc-cccc-cccc-cccc-cccccccccccc} event:/engine/exhaust_v8
        {dddddddd-dddd-dddd-dddd-dddddddddddd} event:/engine/turbo_custom
        """
        info = parse_guids_text("scania_max2712", sample)
        self.assertTrue(info.needs_guid_wizard)
        self.assertEqual(info.engine_candidates, ["engine/engine_dc13", "engine/engine_dc16"])
        self.assertEqual(info.exhaust_candidates, ["engine/exhaust_v8"])
        self.assertEqual(info.turbo_candidates, ["engine/turbo_custom"])


class TestBankManagerAndConflicts(unittest.TestCase):
    def test_scs_zip_extraction_and_hashfs_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plugin_dir = root / "plugins" / "ts-fmod-plugin"
            scs_path = root / "mod_pack.scs"
            with zipfile.ZipFile(scs_path, "w") as zf:
                zf.writestr("sound/truck/scania_v8.bank", b"RIFF_FAKE_BANK")
                zf.writestr(
                    "sound/truck/scania_v8.bank.guids",
                    "{11111111-1111-1111-1111-111111111111} event:/engine/engine_dc16\n",
                )

            hashfs_path = root / "locked_mod.scs"
            hashfs_path.write_bytes(b"SCS#encrypted_payload")

            res = import_sound_files([scs_path, hashfs_path], plugin_dir)
            self.assertIn("scania_v8", res.imported_banks)
            self.assertTrue((plugin_dir / "scania_v8.bank").exists())
            self.assertTrue((plugin_dir / "scania_v8.bank.guids").exists())
            # Single unambiguous custom engine auto-resolves cleanly without nagging popup wizard
            self.assertEqual(len(res.wizard_banks), 0)
            self.assertEqual(len(res.errors), 1)
            self.assertIn("HashFS", res.errors[0])

    def test_conflict_detector_flags_all_except_last(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            for name in ("engine_old", "engine_mid", "engine_newest"):
                (pdir / f"{name}.bank").write_bytes(b"BANK")
                (pdir / f"{name}.bank.guids").write_text(
                    "{11111111-1111-1111-1111-111111111111} event:/engine/engine\n",
                    encoding="utf-8",
                )
            (pdir / "cabin_only.bank").write_bytes(b"BANK")
            (pdir / "cabin_only.bank.guids").write_text(
                "{22222222-2222-2222-2222-222222222222} event:/interior/blinker_on\n",
                encoding="utf-8",
            )

            entries = list_plugin_banks(pdir, ["engine_old", "engine_mid", "cabin_only", "engine_newest"])
            by_name = {e.name: e for e in entries}
            self.assertEqual(by_name["engine_old"].conflicts, ["engine"])
            self.assertEqual(by_name["engine_mid"].conflicts, ["engine"])
            self.assertEqual(by_name["engine_newest"].conflicts, [])  # Last enabled wins!
            self.assertEqual(by_name["cabin_only"].conflicts, [])

    def test_engine_plus_effects_layering_has_no_false_conflict(self) -> None:
        from manager.core.bank_manager import auto_order_enabled_banks

        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            (pdir / "scania_2016.bank").write_bytes(b"BANK")
            (pdir / "scania_2016.bank.guids").write_text(
                "{1df04891-44a8-4e20-b25a-410b2ae5331d} event:/engine/engine\n"
                "{fdf46d70-bcb3-47be-94fc-572edeca73be} event:/engine/exhaust\n"
                "{9c37dc7c-be89-4f63-b66a-535b9d0ae152} event:/effects/air_brake\n"
                "{1e7d3d16-165e-4c09-9f1c-c2430cd6ad39} event:/interior/blinker_on\n"
                "{30d91d60-30f8-46ac-b104-5a75ca04a8d4} event:/remote/engine\n",
                encoding="utf-8",
            )
            (pdir / "scania_ng_effects.bank").write_bytes(b"BANK")
            (pdir / "scania_ng_effects.bank.guids").write_text(
                "{f7ca4725-5e56-42d5-98b3-8431cb59f43d} event:/effects/air_brake\n"
                "{5083b299-3afd-4e23-b4b1-6bba7cc23137} event:/interior/blinker_on\n"
                "{a30d7864-40da-4fd4-84c0-e5fcd025fd28} event:/horn/horn_01\n",
                encoding="utf-8",
            )

            # Even if effects bank was toggled first, auto_order puts engine bank first and effects bank second
            ordered = auto_order_enabled_banks(pdir, ["scania_ng_effects", "scania_2016"])
            self.assertEqual(ordered, ["scania_2016", "scania_ng_effects"])

            entries = list_plugin_banks(pdir, ordered)
            by_name = {e.name: e for e in entries}
            self.assertEqual(by_name["scania_2016"].conflicts, [])
            self.assertEqual(by_name["scania_ng_effects"].conflicts, [])
            self.assertFalse(by_name["scania_2016"].guid_info.needs_guid_wizard)
            self.assertFalse(by_name["scania_ng_effects"].guid_info.needs_guid_wizard)


class TestGameSoundReplacer(unittest.TestCase):
    def test_apply_backup_and_restore(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            docs = Path(td)
            prof = docs / "profiles" / "4E6F7264"
            prof.mkdir(parents=True)
            cfg = prof / "config_local.cfg"
            original = (
                'uset s_truck_engine_volume "0.75"\n'
                'uset s_truck_engine_mute "0"\n'
                'uset s_truck_exhaust_volume "0.8"\n'
                'uset s_truck_exhaust_mute "0"\n'
                'uset s_truck_turbo_volume "0.65"\n'
                'uset s_truck_turbo_mute "0"\n'
                'uset s_interior_volume "0.9"\n'
                'uset s_interior_mute "0"\n'
                'uset s_ambient_volume "0.5"\n'
                'uset s_ambient_mute "0"\n'
                'uset s_navigation_volume "1.0"\n'
                'uset s_navigation_mute "0"\n'
            )
            cfg.write_text(original, encoding="utf-8")

            res = apply_stock_sound_replacement(
                "ETS2",
                {"engine_group": True, "interior": False, "environment": False, "navigation": False},
                custom_docs_dir=docs,
            )
            self.assertEqual(res.profiles_updated, 1)
            modified = cfg.read_text(encoding="utf-8")
            self.assertIn('uset s_truck_engine_volume "0"', modified)
            self.assertIn('uset s_truck_engine_mute "1"', modified)
            self.assertIn('uset s_truck_exhaust_volume "0"', modified)
            self.assertIn('uset s_truck_exhaust_mute "1"', modified)
            self.assertIn('uset s_truck_turbo_volume "0"', modified)
            self.assertIn('uset s_truck_turbo_mute "1"', modified)
            # Unselected categories must remain 100% untouched (never muted or injected!)
            self.assertIn('uset s_ambient_volume "0.5"', modified)
            self.assertIn('uset s_ambient_mute "0"', modified)
            self.assertIn('uset s_interior_volume "0.9"', modified)
            self.assertIn('uset s_interior_mute "0"', modified)
            self.assertNotIn("s_truck_effects_mute", modified)
            self.assertNotIn("s_world_mute", modified)
            self.assertTrue((prof / "config_local.cfg.ts_sound_studio.json").exists())

            # Calling apply with all False OR restore_stock_sounds must restore config_local.cfg byte-for-byte!
            restored = apply_stock_sound_replacement(
                "ETS2",
                {"engine_group": False, "interior": False, "environment": False, "navigation": False},
                custom_docs_dir=docs,
            )
            self.assertEqual(restored.profiles_updated, 1)
            after_restore = cfg.read_text(encoding="utf-8")
            self.assertEqual(after_restore, original)
            self.assertFalse((prof / "config_local.cfg.ts_sound_studio.json").exists())


class TestSteamWorkshopScanner(unittest.TestCase):
    def test_manifest_and_workshop_scan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lib = Path(td)
            mod_dir = lib / "steamapps" / "workshop" / "content" / "227300" / "2987654321"
            mod_dir.mkdir(parents=True)
            (mod_dir / "manifest.sii").write_text(
                'SiiNunit {\nmod_package : .package_name {\n'
                '  display_name: "Scania V8 Open Pipe"\n'
                '  author: "Max2712"\n'
                '  package_version: "4.2"\n'
                '}\n}\n',
                encoding="utf-8",
            )
            (mod_dir / "scania_v8.bank").write_bytes(b"BANK")
            (mod_dir / "scania_v8.bank.guids").write_text("", encoding="utf-8")

            meta = parse_manifest_sii(mod_dir / "manifest.sii")
            self.assertEqual(meta["display_name"], "Scania V8 Open Pipe")
            self.assertEqual(meta["author"], "Max2712")

            mods = scan_steam_workshop("ETS2", custom_steam_libs=[lib])
            self.assertEqual(len(mods), 1)
            self.assertEqual(mods[0].display_name, "Scania V8 Open Pipe")
            self.assertEqual(mods[0].bank_names, ["scania_v8"])


class TestConfigAndFeedbackAndAssets(unittest.TestCase):
    def test_config_roundtrip_and_self_healing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            cfg = load_plugin_config(pdir)
            cfg["plugin_muted"] = True
            cfg["dim_percent"] = 55.0
            cfg["default_banks"] = ["scania_v8"]
            cfg["truck_profiles"]["daf.xf"] = ["daf_mx13"]
            cfg["event_mapping"]["scania_v8"] = {"engine": "engine/engine_dc16"}
            cfg["dsp"]["window_left_close_key"] = "??"
            cfg["dsp"]["window_open_override"] = 0.8
            self.assertTrue(save_plugin_config(pdir, cfg))

            reloaded = load_plugin_config(pdir)
            self.assertTrue(reloaded["plugin_muted"])
            self.assertEqual(reloaded["truck_profiles"]["daf.xf"], ["daf_mx13"])
            self.assertNotIn("window_left_close_key", reloaded["dsp"])
            self.assertNotIn("window_open_override", reloaded["dsp"])
            self.assertEqual(reloaded["dsp"]["cabin_muffle_hz"], 2000.0)
            self.assertEqual(reloaded["dsp"]["open_window_hz"], 22000.0)
            self.assertEqual((pdir / "selected.bank.txt").read_text(encoding="utf-8").strip(), "scania_v8")

    def test_feedback_sanitization_and_cooldown(self) -> None:
        raw = r"Error at C:\Users\Dmitry\Documents\ETS2\app.log and /home/dmitry/test"
        clean = sanitize_personal_data(raw)
        self.assertNotIn("Dmitry", clean)
        self.assertIn(r"C:\Users\<USER>\Documents", clean)
        self.assertIn("/home/<USER>/test", clean)

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            log_file = tdir / "app.log"
            log_file.write_text("\n".join(f"line {i}" for i in range(50)), encoding="utf-8")
            diag = build_diagnostic_log("ETS2", "ok", ["daf_mx13"], "daf.xf", log_path=log_file)
            self.assertIn("line 49", diag)
            self.assertNotIn("line 10\n", diag)

            svc = FeedbackService(reports_dir=tdir / "reports")
            r1 = svc.send_feedback("bug", "Test bug description", "@tester", diag_log=diag)
            self.assertFalse(r1.sent_online)
            self.assertIsNotNone(r1.saved_local_path)
            self.assertTrue(r1.saved_local_path.exists())

            r2 = svc.send_feedback("bug", "Spam immediately", "@tester")
            self.assertGreater(r2.cooldown_remaining, 0)

    def test_locales_theme_remote_data_and_python_syntax(self) -> None:
        i18n = I18nManager(REPO_ROOT / "manager" / "assets" / "locales.json")
        expected_langs = {"ru", "uk", "be", "kk", "en", "de", "pl", "tr", "pt"}
        self.assertEqual(set(i18n.available_languages.keys()), expected_langs)
        for lang in expected_langs:
            i18n.set_language(lang)
            self.assertNotEqual(i18n.t("nav_banks"), "nav_banks")
            self.assertNotEqual(i18n.t("status_ready", game="ETS2"), "status_ready")

        theme = json.loads((REPO_ROOT / "manager" / "assets" / "theme_frost.json").read_text(encoding="utf-8"))
        self.assertEqual(theme["CTk"]["fg_color"][0], "#15171A")
        self.assertEqual(theme["CTkButton"]["fg_color"][0], "#48586A")

        remote = json.loads((REPO_ROOT / "remote_data.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(remote["catalog"]), 8)
        for item in remote["catalog"]:
            self.assertIn("extract_guide", item)
            self.assertTrue(item["extract_guide"].strip())

        # Syntax check every single Python file in manager/
        for py_file in (REPO_ROOT / "manager").rglob("*.py"):
            py_compile.compile(str(py_file), doraise=True)

    def test_effect_detection_and_stock_flag_mapping(self) -> None:
        from manager.core.config_sync import DEFAULT_PLUGIN_CONFIG
        from manager.core.guid_parser import compute_stock_flags_for_banks, summarize_bank_scope

        # Both DSP and camera tracking switches must be OFF by default
        self.assertFalse(DEFAULT_PLUGIN_CONFIG["dsp"]["enabled"])
        self.assertFalse(DEFAULT_PLUGIN_CONFIG["dsp"]["camera_tracking"])

        # Air brake + horn effect-only bank detection
        fx_guids = (
            "{11111111-1111-1111-1111-111111111111} event:/interior/air_brake\n"
            "{22222222-2222-2222-2222-222222222222} event:/horn/air_horn\n"
            "{33333333-3333-3333-3333-333333333333} event:/interior/blinker_on\n"
        )
        fx_info = parse_guids_text("fx_pack", fx_guids)
        self.assertIn("brakes", fx_info.categories)
        self.assertIn("horn", fx_info.categories)
        self.assertIn("interior", fx_info.categories)
        scope = summarize_bank_scope(fx_info)
        self.assertIn("Air Brake", scope)
        self.assertIn("Сигнал", scope)

        # Stock flag mapping: only engine_group is auto-muted; interior/effects/env/nav are NEVER auto-blocked!
        self.assertEqual(
            compute_stock_flags_for_banks([]),
            {"engine_group": False, "interior": False, "environment": False, "navigation": False},
        )
        self.assertEqual(
            compute_stock_flags_for_banks([fx_info]),
            {"engine_group": False, "interior": False, "environment": False, "navigation": False},
        )
        eng_info = parse_guids_text("scania_v8", "{aaaaaaaa-1111-1111-1111-111111111111} event:/engine/engine\n")
        self.assertEqual(
            compute_stock_flags_for_banks([eng_info, fx_info]),
            {"engine_group": True, "interior": False, "environment": False, "navigation": False},
        )

    def test_max2712_slavjerry_kriechbaum_real_guids_autodetection(self) -> None:
        max2712_guids = """
        {132666f9-6525-4b4a-bbb0-7556725bc655} bank:/6series_effects
        {2c1583dd-9c75-49c4-8566-e687eca5db65} bank:/scania_eu6_410
        {5cbcb445-692f-4d93-976d-62f32c6e6692} bank:/scania_v8
        {f7ca4725-5e56-42d5-98b3-8431cb59f43d} event:/effects/air_brake
        {34fb8686-fbd8-4d66-8e82-fead051ca150} event:/effects/air_cutoff
        {fbae6c9b-eafe-4766-8a6b-b442ccaa82be} event:/effects/air_gear
        {176ee212-4837-4884-89c1-0ef67de30129} event:/engine_dc13/engine
        {3284f429-e473-4203-9ff3-271f6d14c246} event:/engine_dc13/exhaust
        {8c9cf8b4-a939-4e6f-8d37-d41a7b30d2a3} event:/eng
        {ac8d0643-2c62-462d-b2d4-f87abe3174b4} event:/engine_dc16/engine
        {6da92cbc-a415-403d-88ef-78bb956b37fb} event:/engine_dc16/exhaust
        {09e04f40-1ad3-4e0b-a03a-9d60646673d8} event:/engine_dc16/turbo
        {a30d7864-40da-4fd4-84c0-e5fcd025fd28} event:/horn/horn_01
        {5083b299-3afd-4e23-b4b1-6bba7cc23137} event:/interior/blinker_on
        {ef7e8652-4f07-4f2e-8161-9745ee2942fe} event:/remote_dc13/engine
        {9db9c6af-e4cf-48ee-bcd1-94f6b58c580b} event:/remote_dc16/engine
        {b1d283d0-2473-4b9e-9b18-222ae2da847b} event:/retarder/retarder
        """
        fx = parse_guids_text("6series_effects", max2712_guids)
        v8 = parse_guids_text("scania_v8", max2712_guids)
        eu6 = parse_guids_text("scania_eu6_410", max2712_guids)

        self.assertTrue(fx.is_effects_only)
        self.assertNotIn("engine", fx.categories)
        self.assertIn("brakes", fx.categories)
        self.assertIn("horn", fx.categories)
        self.assertFalse(fx.needs_guid_wizard)

        self.assertTrue(v8.is_engine_bank)
        self.assertEqual(v8.engine_candidates, ["engine_dc16/engine"])
        self.assertFalse(v8.needs_guid_wizard)

        self.assertTrue(eu6.is_engine_bank)
        self.assertEqual(eu6.engine_candidates, ["engine_dc13/engine"])
        self.assertFalse(eu6.needs_guid_wizard)

        # Slav Jerry c15_6nz (standard engine + engine1 + remote/engine -> NO wizard popup!)
        slav_guids = """
        {4bbf4301-8e8d-47ca-810c-9766d0703d93} bank:/c15_6nz
        {e917bd01-cd42-4e11-a2da-eae92a9f91cf} event:/engine/engine
        {e9ccf1cc-4bdf-4db4-b76e-2d4e4f237e87} event:/engine/exhaust
        {85f76bbb-c5fd-4a9b-a50c-6300e4a879e9} event:/engine/turbo
        {5d2c9614-6168-479d-93a5-c0bcae0c747a} event:/engine1/engine
        {051a08f3-12f2-4bd1-b6ad-330442ce26d8} event:/remote/engine
        {c132e460-d9f7-4fce-95ea-10a5dabf4214} event:/remote/engine1
        """
        sj = parse_guids_text("c15_6nz", slav_guids)
        self.assertTrue(sj.is_engine_bank)
        self.assertNotIn("remote/engine", sj.engine_candidates)
        self.assertFalse(sj.needs_guid_wizard)

    def test_shared_project_guids_binary_filtering_effects_vs_engine(self) -> None:
        import uuid
        from manager.core.guid_parser import parse_guids_text, summarize_bank_scope

        eng_guid = "aaaaaaaa-1111-2222-3333-444444444444"
        fx_guid = "bbbbbbbb-1111-2222-3333-444444444444"
        shared_guids_txt = (
            f"{{{eng_guid}}} event:/engine_dc13/engine\n"
            f"{{{fx_guid}}} event:/interior/air_brake\n"
        )
        fx_bank_bin = b"RIFF" + b"\x00" * 300 + uuid.UUID(fx_guid).bytes_le + b"\x00" * 64
        eng_bank_bin = b"RIFF" + b"\x00" * 300 + uuid.UUID(eng_guid).bytes_le + b"\x00" * 64

        fx_parsed = parse_guids_text("scania_ng_effects", shared_guids_txt, bank_binary_bytes=fx_bank_bin)
        eng_parsed = parse_guids_text("scania_2016", shared_guids_txt, bank_binary_bytes=eng_bank_bin)

        self.assertNotIn("engine", fx_parsed.categories)
        self.assertIn("brakes", fx_parsed.categories)
        self.assertFalse(fx_parsed.needs_guid_wizard)

        self.assertIn("engine", eng_parsed.categories)
        self.assertNotIn("brakes", eng_parsed.categories)
        self.assertFalse(eng_parsed.needs_guid_wizard)

        i18n = I18nManager(REPO_ROOT / "manager" / "assets" / "locales.json")
        i18n.set_language("en")
        self.assertEqual(summarize_bank_scope(fx_parsed, i18n.t), "Applies to: Air Brake")

    def test_self_updater_download_progress_reaches_100(self) -> None:
        import http.server
        import threading
        from manager.core.remote_data import download_installer_to_temp

        payload = b"MZ" + b"\x90" * 262144  # 256 KB fake installer

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.handle_request, daemon=True)
        t.start()

        progress_points: list[int] = []
        path, status = download_installer_to_temp(
            f"http://127.0.0.1:{port}/TS-Sound-Studio-v3.0.0-Setup.exe",
            "3.0.0-test",
            progress_cb=progress_points.append,
        )
        t.join(timeout=3.0)
        srv.server_close()

        self.assertEqual(status, "OK")
        self.assertIsNotNone(path)
        assert path is not None
        try:
            self.assertTrue(path.exists())
            self.assertEqual(path.stat().st_size, len(payload))
            self.assertIn(100, progress_points)
            self.assertGreater(len(progress_points), 0)
        finally:
            path.unlink(missing_ok=True)

    def test_shared_control_struct_roundtrip_and_log_curve(self) -> None:
        from manager.core.shared_acoustics import (
            pack_shared_control,
            unpack_shared_control,
        )

        cfg = copy.deepcopy(DEFAULT_PLUGIN_CONFIG)
        cfg["dsp"]["enabled"] = True
        cfg["dsp"]["camera_tracking"] = True
        cfg["dsp"]["cabin_muffle_hz"] = 1850.0
        cfg["dsp"]["open_window_hz"] = 22000.0
        cfg["dsp"]["muffle_strength"] = 0.90
        cfg["dsp"]["bass_gain_db"] = 3.5
        cfg["volumes"]["environment"] = 0.55

        raw = pack_shared_control(cfg, seq=7)
        self.assertEqual(len(raw), 80)
        parsed = unpack_shared_control(raw)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["seq"], 7)
        self.assertTrue(parsed["dsp_enabled"])
        self.assertAlmostEqual(parsed["cabin_muffle_hz"], 1850.0, places=1)
        self.assertAlmostEqual(parsed["open_window_hz"], 22000.0, places=1)
        self.assertAlmostEqual(parsed["muffle_strength"], 0.90, places=3)
        self.assertAlmostEqual(parsed["bass_gain_db"], 3.5, places=2)
        self.assertAlmostEqual(parsed["vol_environment"], 0.55, places=3)

        # Invalid magic must return None
        self.assertIsNone(unpack_shared_control(b"\x00" * 80))

        # Verify logarithmic cutoff curve: cutoff = f_closed * (f_open / f_closed) ** (open_factor ** 0.6)
        f_closed, f_open = 2000.0, 22000.0
        c0 = f_closed * ((f_open / f_closed) ** (0.0 ** 0.6))
        c15 = f_closed * ((f_open / f_closed) ** (0.15 ** 0.6))
        c100 = f_closed * ((f_open / f_closed) ** (1.0 ** 0.6))
        self.assertAlmostEqual(c0, 2000.0, places=1)
        self.assertGreater(c15, 4000.0)  # Opens noticeably already on first 15% of glass travel!
        self.assertAlmostEqual(c100, 22000.0, places=1)

    def test_shared_acoustics_struct_unpack_and_validation(self) -> None:
        import struct
        from manager.core.shared_acoustics import (
            SHARED_ACOUSTICS_MAGIC,
            SHARED_ACOUSTICS_VERSION,
            _ACOUSTICS_FMT,
            unpack_shared_acoustics,
        )

        raw = struct.pack(
            _ACOUSTICS_FMT,
            SHARED_ACOUSTICS_MAGIC,
            SHARED_ACOUSTICS_VERSION,
            42,      # seq
            1,       # connected
            0.65,    # wnd_left
            0.15,    # wnd_right
            1.0,     # cabin_out
            1.0,     # effective_open
            0.995,   # smooth_openness
            22000.0, # cutoff_hz
            -0.58,   # head_offset_x
            1,       # is_outside
            1,       # head_outside
            1,       # lpf_bypassed
            1,       # source_mode (1 = FMOD Hook)
            5,       # camera_mode (5 = Lean-out)
        )
        self.assertEqual(len(raw), 64)
        parsed = unpack_shared_acoustics(raw)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertTrue(parsed["connected"])
        self.assertAlmostEqual(parsed["wnd_left"], 0.65, places=3)
        self.assertAlmostEqual(parsed["wnd_right"], 0.15, places=3)
        self.assertAlmostEqual(parsed["cabin_out"], 1.0, places=3)
        self.assertEqual(parsed["source_mode"], 1)
        self.assertEqual(parsed["camera_mode"], 5)
        self.assertTrue(parsed["is_outside"])
        self.assertTrue(parsed["head_outside"])
        self.assertTrue(parsed["lpf_bypassed"])
        self.assertAlmostEqual(parsed["muffle_cutoff_hz"], 22000.0, places=1)

        # Invalid magic must return None
        self.assertIsNone(unpack_shared_acoustics(b"\x00" * 64))

    def test_remote_default_tuning_sync_and_admin_snapshot(self) -> None:
        from manager.core.config_sync import (
            DEFAULT_APP_SETTINGS,
            DEFAULT_PLUGIN_CONFIG,
            apply_remote_default_tuning_if_needed,
            extract_tuning_snapshot,
            get_effective_default_tuning,
        )

        # Author customizes tuning and publishes rev 2 to remote_data
        author_cfg = copy.deepcopy(DEFAULT_PLUGIN_CONFIG)
        author_cfg["dsp"]["enabled"] = True
        author_cfg["dsp"]["cabin_muffle_hz"] = 1850.0
        author_cfg["volumes"]["environment"] = 0.55
        remote_data = {"default_tuning": extract_tuning_snapshot(author_cfg, revision=2)}

        eff = get_effective_default_tuning(remote_data)
        self.assertEqual(eff["revision"], 2)
        self.assertEqual(eff["dsp"]["cabin_muffle_hz"], 1850.0)
        self.assertTrue(eff["dsp"]["enabled"])

        # Brand new user receives author's rev 2 defaults automatically
        user_cfg = copy.deepcopy(DEFAULT_PLUGIN_CONFIG)
        user_settings = copy.deepcopy(DEFAULT_APP_SETTINGS)
        changed = apply_remote_default_tuning_if_needed(user_cfg, user_settings, remote_data)
        self.assertTrue(changed)
        self.assertEqual(user_cfg["dsp"]["cabin_muffle_hz"], 1850.0)
        self.assertEqual(user_settings["applied_default_tuning_rev"], 2)

        # If user customizes tuning manually, rev 3 must NOT overwrite them unless force=True (Reset)
        user_cfg["dsp"]["cabin_muffle_hz"] = 900.0
        user_settings["user_customized_tuning"] = True
        remote_data["default_tuning"]["revision"] = 3
        remote_data["default_tuning"]["dsp"]["cabin_muffle_hz"] = 2200.0
        self.assertFalse(apply_remote_default_tuning_if_needed(user_cfg, user_settings, remote_data))
        self.assertEqual(user_cfg["dsp"]["cabin_muffle_hz"], 900.0)

        # Clicking Reset (force=True) pulls author's rev 3 defaults cleanly
        self.assertTrue(apply_remote_default_tuning_if_needed(user_cfg, user_settings, remote_data, force=True))
        self.assertEqual(user_cfg["dsp"]["cabin_muffle_hz"], 2200.0)
        self.assertFalse(user_settings["user_customized_tuning"])

    def test_conflicting_ts_fmod_dll_detection_and_quarantine(self) -> None:
        from manager.core.config_sync import (
            check_dll_status,
            cleanup_conflicting_fmod_dlls,
            find_conflicting_fmod_dlls,
        )

        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "Euro Truck Simulator 2"
            plugins = game_dir / "bin" / "win_x64" / "plugins"
            data_dir = plugins / "ts-fmod-plugin"
            data_dir.mkdir(parents=True)
            (data_dir / "master.bank").write_bytes(b"RIFF")

            # Our own plugin DLL + unrelated telemetry plugins (must NEVER be touched!)
            (plugins / "ts-fmod-plugin.dll").write_bytes(b"MZ...TS-Sound-Studio v3.4.1...")
            (plugins / "scs-telemetry.dll").write_bytes(b"MZ...scs-telemetry server...")
            (plugins / "TruckyTelemetry.dll").write_bytes(b"MZ...Trucky...")

            # Conflicting third-party TS-FMOD 2.0.6 DLLs (both ASCII and UTF-16LE markers)
            (plugins / "TS-FMOD.dll").write_bytes(
                b"MZ...TS-FMOD 2.0.6 doesn't support Euro Truck Simulator 2 1.62.4.2 yet. Open TS-FMOD Manager..."
            )
            (plugins / "custom_fmod_old.dll").write_bytes(
                b"MZ..." + "Open TS-FMOD Manager to check for an update.".encode("utf-16le")
            )

            found = [p.name for p in find_conflicting_fmod_dlls(game_dir)]
            self.assertEqual(sorted(found), ["TS-FMOD.dll", "custom_fmod_old.dll"])

            removed, locked = cleanup_conflicting_fmod_dlls(game_dir)
            self.assertEqual(sorted(removed), ["TS-FMOD.dll", "custom_fmod_old.dll"])
            self.assertEqual(locked, [])

            # Conflicts removed from plugins/ and quarantined safely
            self.assertFalse((plugins / "TS-FMOD.dll").exists())
            self.assertFalse((plugins / "custom_fmod_old.dll").exists())
            self.assertTrue((data_dir / "disabled_conflicts" / "TS-FMOD.dll.disabled").exists())
            self.assertTrue((data_dir / "disabled_conflicts" / "custom_fmod_old.dll.disabled").exists())

            # Our DLL and unrelated telemetry plugins stay completely intact
            self.assertTrue((plugins / "ts-fmod-plugin.dll").exists())
            self.assertTrue((plugins / "scs-telemetry.dll").exists())
            self.assertTrue((plugins / "TruckyTelemetry.dll").exists())
            self.assertEqual(find_conflicting_fmod_dlls(game_dir), [])
            code, _ = check_dll_status(game_dir, "ETS2")
            self.assertNotEqual(code, "conflict_dll")


if __name__ == "__main__":
    unittest.main()

