"""Cut video 5, version 3: version 2 (make_v2.py, everything as there) on the new UI, with both bonus tracks.

The app demo is a new live recording (record_app.py): the UI with the side bar, the habits from the planner log
(bonus track A) in their new panel, and after them bonus track B: Agnes assesses the news, says why the drought in
Thailand is a risk for the plan, drafts the inquiries (never sent), reads Lotavana's reply and proposes its limit of
3,000 units as a rule, which Bart approves. Narrator lines d11 and d12.

    demo/v5/serve.sh &   then   python demo/v5/record_app.py --url http://localhost:8013   (about 20 minutes)
    PW_PYTHON=python .venv/bin/python demo/v5/make_v3.py

Writes demo/out/v5-bart-v3.mp4 and .srt. Version 2's app recording is kept as demo/build/v5/app-v2.mp4.
"""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("make_v2", Path(__file__).with_name("make_v2.py"))
v2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v2)

v2.DEMO_BEATS = v2.make_v5.DEMO_BEATS + [("d11", "habit_done>drafts_seen"), ("d12", "drafts_seen>signal_done")]
v2.TAG, v2.OUT_NAME = "v5c", "v5-bart-v3.mp4"

if __name__ == "__main__":
    v2.main()
