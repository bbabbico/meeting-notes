# 회의록

회의를 받아적고, 여럿이 함께 문서를 쓰고, 쓰던 클로드나 ChatGPT 앱에 "회의록 정리해줘"라고 말하면 문서에 정리되는 윈도우 앱.

- **받아쓰기**: Whisper(large-v3-turbo)를 팀의 PC에서 돌린다. 소리는 외부 서비스로 나가지 않고 저장되지 않는다.
  - **화상회의**: 내 마이크와 PC에서 나는 상대방 소리를 따로 들어 "나"와 "상대방"을 구분해 적는다. 상대방은 이 앱이 없어도 된다.
  - **모델을 돌릴 PC 고르기**: 회의하는 PC가 느리면 모델이 있는 팀원의 PC에 맡긴다. 소리는 팀 키로 암호화해 그 PC로만 보낸다.
- **함께 쓰기**: 중앙 서버가 없다. 앱마다 전체 사본을 갖고, 켜질 때 서로 맞춘 뒤 바뀐 것만 주고받는다.
- **AI 정리**: API 키 없이 MCP로 연결한다. 정리를 부탁하면 그 회의의 글이 해당 AI 서비스로 전송된다.

## 설치

1. Releases에서 `meeting-notes-setup-x.y.z.exe`를 받아 실행한다. 서명이 없어서 "Windows의 PC 보호" 창이 뜨면 **추가 정보 → 실행**을 누른다.
2. 처음 켤 때 방화벽 창이 뜨면 허용한다. 막으면 다른 PC와 연결되지 않을 수 있다.
3. 설치할 때 음성 인식 모델(1.5GB)을 받을지 고른다. 팀에 모델이 있는 PC가 한 대는 있어야 받아쓸 수 있다.
4. **AI 연결**을 누른 뒤 클로드/ChatGPT를 완전히 껐다 켠다.

필요한 것: Windows 10(1809) 이상 64비트, WebView2(윈도우 11에는 기본 포함).

## 함께 쓰기

**초대**에서 코드를 복사해 보낸다. 코드를 가진 사람은 그 팀의 모든 회의를 보고 고칠 수 있으니 비밀번호처럼 다룬다.

- 같은 네트워크에서는 서로 자동으로 찾는다. 떨어져 있으면 Tailscale 같은 VPN이 필요하다.
- 최신 내용을 가진 앱이 하나는 켜져 있어야 다른 앱이 받아 간다.
- 포트: TCP 47602(동기화), UDP 47601(찾기). 내용은 팀 키로 암호화된다.

회의와 설정은 `%USERPROFILE%\.meeting-notes`에 있고, 앱을 지워도 남는다.

## 알아둘 점

- 화상회의 앱에서 음소거해도 이 앱은 내 마이크를 계속 듣는다.
- 화상회의 중 다른 영상이나 음악을 틀면 그 소리도 "상대방"으로 적힌다.
- 상대방이 여러 명이어도 모두 "상대방"으로 적힌다.
- 받아쓰기 전에 상대방에게 알린다.

## 라이선스

[MIT](LICENSE). 설치 파일에 함께 들어가는 오픈소스의 라이선스는 설치 폴더의 `THIRD_PARTY_LICENSES.txt`에 있다. 편집기 [BlockNote](https://github.com/TypeCellOS/BlockNote)는 MPL-2.0이며 고치지 않고 그대로 쓴다.

## 개발

```powershell
.\start.cmd                      # 개발 실행 (먼저 web에서 npm ci; npm run build)
.\build.ps1 -Version 0.2.0       # 설치 파일 만들기 (Inno Setup 6 필요)
.venv\Scripts\python test_sync.py
.venv\Scripts\python test_session.py
.venv\Scripts\python recorder.py
.venv\Scripts\python connect_ai.py
```

| 파일 | 하는 일 |
|---|---|
| `app.py` | 창, 이 PC 전용 웹서버, 전체 연결 |
| `sync.py` | 앱끼리 직접 동기화 |
| `capture.py` | 마이크와 PC 소리 듣기 |
| `recorder.py` | 말 자르기, 되울림 제거, 받아쓰기 |
| `session.py` | 듣는 PC와 받아쓰는 PC 잇기 |
| `mcp_server.py` | AI 앱이 부르는 MCP 서버 |
| `connect_ai.py` | AI 앱 설정에 등록/해제 |
| `web/` | 화면 (React, BlockNote, Yjs) |
