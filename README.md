# Melody Studio — Gemini 악보 판독 & MP3 제작 웹앱

악보 이미지를 **Gemini Vision (Interactions API)** 으로 분석해 구조화된 JSON 음표 데이터로 변환한 뒤, **Python 마디 박자 검증 → MIDI 생성 → FluidSynth + SoundFont (또는 NumPy 피아노 폴백) → FFmpeg MP3 (192 kbps)** 로 변환하는 웹 애플리케이션입니다.

## 핵심 아키텍처

1. **악보 판독 (Gemini API)**: `google-genai` SDK의 `client.interactions.create()` + Structured Output (`response_format`)으로 조표, 박자표, 마디별 음표(MIDI 번호·박자·붙임줄·쉼표·가사)를 JSON으로 추출합니다.
2. **캐싱으로 API 비용 절감**: 이미지 해시(`SHA-256`)별로 판독 JSON을 `data/scores/`에 저장합니다. 이후 BPM 변경, 조옮김, 악기 변경, 반복 연주, 오타 수정, MP3 재생성은 **Gemini API를 다시 호출하지 않습니다.**
3. **Python 박자 검증**: 각 마디의 음표·쉼표 합계가 박자표(예: 4/4 → 4박)와 일치하는지 자동 검증하며, 화면에서 JSON을 직접 수정해 재검증할 수 있습니다.
4. **음원 합성 & MP3 변환**: `mido`로 MIDI를 생성하고 `FluidSynth + SoundFont(.sf2)`(미설치 시 NumPy 피아노 폴백)로 WAV를 합성한 뒤 `FFmpeg`로 192 kbps MP3로 인코딩합니다.

## 실행 방법

```powershell
# 1. 환경 변수 설정 (.env.example 복사 후 GEMINI_API_KEY 입력)
Copy-Item .env.example .env

# 2. 서버 실행
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

브라우저에서 `http://127.0.0.1:8000` 을 열면 바로 사용할 수 있습니다.
- `GEMINI_API_KEY`가 없어도 **샘플 악보 불러오기** 버튼으로 마디 검증, BPM 계산기, 조옮김, MP3 생성을 즉시 테스트할 수 있습니다.
- 고품질 피아노 음색을 위해 `assets/` 폴더에 `.sf2` SoundFont 파일을 넣으면 자동으로 FluidSynth 엔진으로 전환됩니다.
