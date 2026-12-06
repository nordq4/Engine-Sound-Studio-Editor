"""Comprehensive unit tests for TS-Sound-Studio core modules, JSON assets, and plugin compatibility."""

from __future__ import annotations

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
            self.assertEqual(len(res.wizard_banks), 1)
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
                {"engine_group": True, "interior": False, "environment": True, "navigation": False},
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
            self.assertIn('uset s_ambient_volume "0"', modified)
            self.assertIn('uset s_ambient_mute "1"', modified)
            self.assertIn('uset s_interior_volume "0.9"', modified)
            self.assertIn('uset s_interior_mute "0"', modified)
            self.assertTrue((prof / "config_local.cfg.ts_sound_studio.bak").exists())

            restored = restore_stock_sounds("ETS2", custom_docs_dir=docs)
            self.assertEqual(restored.profiles_updated, 1)
            after_restore = cfg.read_text(encoding="utf-8")
            self.assertIn('uset s_truck_engine_volume "0.75"', after_restore)
            self.assertIn('uset s_truck_engine_mute "0"', after_restore)
            self.assertIn('uset s_ambient_volume "0.5"', after_restore)
            self.assertIn('uset s_ambient_mute "0"', after_restore)
            self.assertFalse((prof / "config_local.cfg.ts_sound_studio.bak").exists())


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
    def test_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            cfg = load_plugin_config(pdir)
            cfg["plugin_muted"] = True
            cfg["dim_percent"] = 55.0
            cfg["default_banks"] = ["scania_v8"]
            cfg["truck_profiles"]["daf.xf"] = ["daf_mx13"]
            cfg["event_mapping"]["scania_v8"] = {"engine": "engine/engine_dc16"}
            self.assertTrue(save_plugin_config(pdir, cfg))

            reloaded = load_plugin_config(pdir)
            self.assertTrue(reloaded["plugin_muted"])
            self.assertEqual(reloaded["truck_profiles"]["daf.xf"], ["daf_mx13"])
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
        self.assertEqual(theme["CTk"]["fg_color"][0], "#1C1F24")
        self.assertEqual(theme["CTkButton"]["fg_color"][0], "#A8D8F0")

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

        # Stock flag mapping: empty -> all False; fx-only -> interior True, engine_group False
        self.assertEqual(
            compute_stock_flags_for_banks([]),
            {"engine_group": False, "interior": False, "environment": False, "navigation": False},
        )
        self.assertEqual(
            compute_stock_flags_for_banks([fx_info]),
            {"engine_group": False, "interior": True, "environment": False, "navigation": False},
        )

    def test_shared_project_guids_binary_filtering_effects_vs_engine(self) -> None:
        import uuid
        from manager.core.guid_parser import parse_guids_text, summarize_bank_scope

        eng_guid = "aaaaaaaa-1111-2222-3333-444444444444"
        fx_guid = "bbbbbbbb-1111-2222-3333-444444444444"
        shared_guids_txt = (
            f"{{{eng_guid}}} event:/engine_dc13/engine\n"
            f"{{{fx_guid}}} event:/interior/air_brake\n"
        )
        # Simulated RIFF FMOD binary for scania_ng_effects.bank containing ONLY fx_guid
        fx_bank_bin = b"RIFF" + b"\x00" * 300 + uuid.UUID(fx_guid).bytes_le + b"\x00" * 64
        # Simulated RIFF FMOD binary for scania_2016.bank containing ONLY eng_guid
        eng_bank_bin = b"RIFF" + b"\x00" * 300 + uuid.UUID(eng_guid).bytes_le + b"\x00" * 64

        fx_parsed = parse_guids_text("scania_ng_effects", shared_guids_txt, bank_binary_bytes=fx_bank_bin)
        eng_parsed = parse_guids_text("scania_2016", shared_guids_txt, bank_binary_bytes=eng_bank_bin)

        self.assertNotIn("engine", fx_parsed.categories)
        self.assertIn("brakes", fx_parsed.categories)
        self.assertFalse(fx_parsed.needs_guid_wizard)

        self.assertIn("engine", eng_parsed.categories)
        self.assertNotIn("brakes", eng_parsed.categories)
        self.assertTrue(eng_parsed.needs_guid_wizard)

        # Also test English localization of summarize_bank_scope
        i18n = I18nManager(REPO_ROOT / "manager" / "assets" / "locales.json")
        i18n.set_language("en")
        self.assertEqual(summarize_bank_scope(fx_parsed, i18n.t), "Applies to: Air Brake")


if __name__ == "__main__":
    unittest.main()
