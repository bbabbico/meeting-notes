# 회의록

회의를 받아적고, 여럿이 함께 문서를 쓰고, 쓰던 클로드나 ChatGPT 앱에 "회의록 정리해줘"라고 말하면 문서에 정리되는 윈도우 앱.

- **받아쓰기**: 각자 자기 PC에서 참여하면 누가 언제 무슨 말을 했는지 이름이 붙는다. 소리는 외부 서비스로 나가지 않고 저장되지 않는다.
  - **모델**: 기본은 [TinyASR](https://github.com/dkaraush/tinyasr)(36MB, 앱에 포함). Whisper(large-v3-turbo, 1.5GB)는 골라서 설치한다. Whisper가 있는 팀원의 PC에 맡길 수도 있고, 그때만 소리가 팀 키로 암호화되어 그 PC로 간다.
  - **같은 방**: 한 사람의 말이 여러 마이크에 잡히면 가장 크게 들린 것만 남긴다.
  - **외부 사람과 화상회의**: 한 명이 "외부 사람 말도 적기"를 켜면 PC에서 나는 소리를 들어 "외부"로 적는다. 상대방은 앱이 없어도 된다.
- **음성 통화**: 앱 안에서 바로 통화한다. 통화용 서버 없이 앱끼리의 연결로 목소리를 보낸다(WebRTC, 양 끝에서 암호화).
- **함께 쓰기**: 중앙 서버가 없다. 앱마다 전체 사본을 갖고, 켜질 때 서로 맞춘 뒤 바뀐 것만 주고받는다.
- **AI 정리**: API 키 없이 MCP로 연결한다. 정리를 부탁하면 그 회의의 글이 해당 AI 서비스로 전송된다.

## 설치

1. Releases에서 `meeting-notes-setup-x.y.z.exe`를 받아 실행한다. 서명이 없어서 "Windows의 PC 보호" 창이 뜨면 **추가 정보 → 실행**을 누른다.
2. 처음 켤 때 방화벽 창이 뜨면 허용한다. 막으면 다른 PC와 연결되지 않을 수 있다.
3. Whisper도 쓸 거면 설치할 때 고른다(1.5GB). 안 골라도 나중에 앱에서 추가할 수 있다.
4. **AI 연결**을 누른 뒤 클로드/ChatGPT를 완전히 껐다 켠다.

필요한 것: Windows 10(1809) 이상 64비트, WebView2(윈도우 11에는 기본 포함).

## 함께 쓰기

**초대**에서 코드를 복사해 보낸다. 코드를 가진 사람은 그 팀의 모든 회의를 보고 고칠 수 있으니 비밀번호처럼 다룬다.

- **통화**는 사람마다 직접 이으므로 몇 명 단위 회의에 맞다. 마이크 단추는 통화와 받아쓰기를 함께 끄고, 소리 단추는 통화 상대의 목소리를 끈다.
- **나가기**는 내 통화와 받아쓰기만 멈추고 회의에서 나온다. 팀에서 빠지려면 **초대 → 팀 나가기**를 누른다.
- 같은 네트워크에서는 서로 자동으로 찾아 바로 잇는다.
- 다른 네트워크에서는 [iroh](https://github.com/n0-computer/iroh)로 잇는다. 중계 서버가 서로를 소개하면 대부분 두 PC가 직접 주고받고, 안 되면 중계 서버를 거친다. **팀 → 연결**에서 지금 어떤 길인지 보거나 끌 수 있다.
- 최신 내용을 가진 앱이 하나는 켜져 있어야 다른 앱이 받아 간다.
- 중계 서버는 n0(iroh 개발사)의 무료 공용 서버다. 싱가포르(`aps1-1.relay.n0.iroh.link`)를 먼저 쓰고, 안 되면 미국/유럽 서버를 쓴다. 문서를 보관하지 않고 내용은 암호화되어 못 읽지만, 접속한 IP 주소와 누가 누구와 이어졌는지는 알 수 있다. 개발/취미용이라 속도 제한이 있고 가동 보장이 없다.
- 직접 중계 서버를 두려면 [iroh-relay](https://github.com/n0-computer/iroh/tree/main/iroh-relay)를 띄우고 `config.json`에 `"relay": "https://…"`를 적는다.
- 포트: TCP 47602(동기화), UDP 47601(찾기). 내용은 팀 키로 암호화된다.

회의와 설정은 `%USERPROFILE%\.meeting-notes`에 있고, 앱을 지워도 남는다.

## 알아둘 점

- 통화를 처음 쓸 때 창에 뜨는 마이크 사용 요청을 허용해야 한다.
- 통화할 때는 이어폰을 쓰는 게 좋다. 스피커 소리가 마이크로 되돌아온 말은 지우지만 완벽하지 않다.
- 화상회의 앱에서 음소거해도 이 앱은 내 마이크를 계속 듣는다. 이 앱의 마이크 단추로 따로 끈다.
- 참여하지 않은 사람의 말은 적히지 않거나, 같은 방이면 마이크가 가까운 다른 사람 이름으로 적힐 수 있다.
- "외부 사람 말도 적기"를 켠 PC에서 튼 영상이나 음악도 "외부"로 적힌다. 외부 사람이 여러 명이어도 모두 "외부"다.
- 한국어 모델이라 영어 단어는 한글로 적을 때가 있다.
- 받아쓰기 전에 상대방에게 알린다.

## 라이선스

[MIT](LICENSE). 설치 파일에 함께 들어가는 오픈소스의 라이선스는 설치 폴더의 `THIRD_PARTY_LICENSES.txt`에 있다. 편집기 [BlockNote](https://github.com/TypeCellOS/BlockNote)는 MPL-2.0이며 고치지 않고 그대로 쓴다.

## 개발

```powershell
.\start.cmd                      # 개발 실행 (먼저 installer\tinyasr.ps1, web에서 npm ci; npm run build)
.\build.ps1 -Version 0.5.0       # 설치 파일 만들기 (Inno Setup 6, 처음엔 Rust도 필요)
.venv\Scripts\python test_sync.py
.venv\Scripts\python test_session.py
.venv\Scripts\python test_call.py
.venv\Scripts\python test_net.py     # 인터넷 필요
.venv\Scripts\python recorder.py
.venv\Scripts\python lines.py
.venv\Scripts\python connect_ai.py
```

| 파일 | 하는 일 |
|---|---|
| `app.py` | 창, 이 PC 전용 웹서버, 전체 연결 |
| `sync.py` | 앱끼리 직접 동기화 |
| `net.py` | 다른 네트워크의 앱과 잇기 |
| `call.py` | 음성 통화 패킷 나르기 |
| `capture.py` | 마이크와 PC 소리 듣기 |
| `recorder.py` | 말 자르기, 되울림 제거, 받아쓰기 |
| `lines.py` | 겹친 말 지우기, 말한 순서 |
| `session.py` | 듣는 PC와 받아쓰는 PC 잇기 |
| `mcp_server.py` | AI 앱이 부르는 MCP 서버 |
| `connect_ai.py` | AI 앱 설정에 등록/해제 |
| `web/` | 화면 (React, BlockNote, Yjs) |
