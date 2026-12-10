from __future__ import annotations

import sys
from pathlib import Path

from app.gemini_analyzer import analyze_sheet_music_image
from app.omr_analyzer import analyze_sheet_music_with_homr
from tests.test_accuracy import build_reference_yesunim_score, evaluate_score_accuracy


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python -m tests.run_benchmark <sheet_image_path> [model] [thinking]")
        sys.exit(1)

    img_path = Path(sys.argv[1])
    model = sys.argv[2] if len(sys.argv) > 2 else "gemini-3.5-flash-lite"
    thinking = sys.argv[3] if len(sys.argv) > 3 else "medium"
    img_bytes = img_path.read_bytes()

    def on_prog(ev: dict) -> None:
        pct = ev.get("percent", 0)
        stage = ev.get("stage", "")
        msg = ev.get("message", "")
        print(f"  [{pct:3d}%] {stage}: {msg}", flush=True)

    if model == "homr-local":
        pred, model_used, metrics = analyze_sheet_music_with_homr(
            img_bytes,
            source_filename=img_path.name,
            progress_callback=on_prog,
        )
    else:
        pred, model_used, metrics = analyze_sheet_music_image(
            img_bytes,
            mime_type="image/jpeg",
            model=model,
            thinking_level=thinking,
            use_line_cache=False,
            progress_callback=on_prog,
        )

    ref = build_reference_yesunim_score()
    acc = evaluate_score_accuracy(ref, pred, bpm=76)

    print("\n=== LINE-BY-LINE ACCURACY BENCHMARK ===")
    print(
        f"Model: {metrics.model_used} | Systems: {metrics.systems_detected} | "
        f"API calls: {metrics.api_calls} (rereads: {metrics.reread_calls})"
    )
    print(
        f"Time: {metrics.total_seconds}s | Tokens: in={metrics.input_tokens}, "
        f"out={metrics.output_tokens}, total={metrics.total_tokens} | "
        f"Est Cost: ${metrics.estimated_cost_usd:.5f}"
    )
    print(
        f"Header: title={pred.title!r}, key={pred.key_signature}, "
        f"time={pred.time_signature}, measures={len(pred.measures)}"
    )
    print(f"Pitch Accuracy:    {acc.pitch_accuracy_pct}% ({acc.matched_notes}/{acc.total_ref_notes})")
    print(f"Duration Accuracy: {acc.duration_accuracy_pct}%")
    print(f"Beat Accuracy:     {acc.measure_beat_accuracy_pct}%")
    print(f"Repeat Match:      {acc.repeat_match}")
    print(
        f"Duration Error:    {acc.duration_error_seconds}s "
        f"(ref={acc.ref_duration_seconds}s vs pred={acc.pred_duration_seconds}s)"
    )
    for m in pred.measures[:8]:
        notes_s = ", ".join(f"{n.pitch_name}({n.beats})" for n in m.notes)
        print(f"  M{m.number:02d}: {notes_s}")


if __name__ == "__main__":
    main()
