# olly-watch

올리 사이트가 멈추면(결제 한도로 꺼짐·서버 오류·연결 안 됨) 선생님 휴대폰으로 바로 알려 주는 감시. PC가 꺼져 있어도 GitHub Actions에서 돈다.

- 1분마다 확인, 연속 3번 실패하면 알림 한 번(멈춘 뒤 약 2~3분). 다시 열리면 '다시 열렸어요' 한 번.
- 공개 저장소라 GitHub Actions 시간이 무료다(비공개로 바꾸면 감시가 스스로 멈춤).
- 비밀은 저장소 Secrets의 `WATCH_KEY` 하나(감시 전용 열쇠 — 알림 묶음 받기·다시 열렸어요 보내기만 됨). 코드에는 사이트 주소와 확인 방법만 있다.
- 시험: Actions → test → Run workflow. 끄기: Actions → watch → Disable workflow.
- 사이트 쪽 확인 길: homework_app 저장소 `web/lib/watch.js`.

알림은 빨리 알려 줄 뿐, 사이트를 다시 켜지는 않는다(결제 한도면 Vercel 결제 화면에서 사람이 풀어야 함).
