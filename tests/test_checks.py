import unittest
from avqa.checks import parse_silences, parse_black, parse_loudnorm, verdict, Thresholds

SIL = """
[silencedetect @ 0x1] silence_start: 252.417
[silencedetect @ 0x1] silence_end: 256.53 | silence_duration: 4.113
[silencedetect @ 0x1] silence_start: 300.0
[silencedetect @ 0x1] silence_end: 303.27 | silence_duration: 3.27
"""

LOUD = """[Parsed_loudnorm_0 @ 0x2] 
{
\t"input_i" : "-16.31",
\t"input_tp" : "-1.72",
\t"input_lra" : "6.20",
\t"input_thresh" : "-27.10",
\t"output_i" : "-16.00"
}"""

BLACK = "[blackdetect @ 0x3] black_start:0 black_end:4.0 black_duration:4.0\n"


class T(unittest.TestCase):
    def test_silences(self):
        s = parse_silences(SIL)
        self.assertEqual(len(s), 2)
        self.assertAlmostEqual(s[0]["duration"], 4.113)
        self.assertAlmostEqual(s[1]["start"], 300.0)

    def test_loudnorm(self):
        l = parse_loudnorm(LOUD)
        self.assertAlmostEqual(l["input_i"], -16.31)
        self.assertAlmostEqual(l["input_tp"], -1.72)

    def test_black(self):
        self.assertEqual(len(parse_black(BLACK)), 1)

    def test_verdict_flags_unintended_not_expected(self):
        th = Thresholds(gap_min=3.0, gap_max=3.4)
        rep = verdict(parse_silences(SIL), {"input_i": -16.2, "input_tp": -1.5},
                      parse_black(BLACK), th, 500.0, True, auto_range=False)
        # 4.113 gap is outside 3.0-3.4 -> unintended; 3.27 is fine
        self.assertEqual(rep["unintended_silences"], 1)
        self.assertFalse(rep["ok"])

    def test_verdict_pass(self):
        th = Thresholds()
        rep = verdict([], {"input_i": -16.0, "input_tp": -1.2}, [], th, 100.0, True)
        self.assertTrue(rep["ok"])

    def test_auto_range_ignores_fixed_design_gap(self):
        th = Thresholds()
        sil = [{"start": 10.0, "end": 13.1, "duration": 3.1},
               {"start": 40.0, "end": 43.2, "duration": 3.2},
               {"start": 70.0, "end": 73.1, "duration": 3.1}]
        rep = verdict(sil, {"input_i": -16, "input_tp": -1.2}, [], th, 200.0, True)
        self.assertTrue(rep["ok"])
        sil.append({"start": 100.0, "end": 104.0, "duration": 4.0})
        rep = verdict(sil, {"input_i": -16, "input_tp": -1.2}, [], th, 200.0, True)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["unintended_silences"], 1)

    def test_loudness_skip_is_not_a_failure(self):
        rep = verdict([], None, [], Thresholds(), 10.0, True, skip_loudness=True)
        self.assertTrue(rep["ok"])

    def test_no_audio_fails(self):
        rep = verdict([], None, [], Thresholds(), 10.0, False)
        self.assertFalse(rep["ok"])


if __name__ == "__main__":
    unittest.main()
