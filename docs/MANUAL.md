# review-desk 1.2.0 · 手工验收 / Manual acceptance

以下项目要在浏览器中操作。每次改动页面后重做，哪些没手工验过见文末。请用独立测试目录、同一浏览器配置、无声且超过 66 秒的视频。不要用接口测试代替。

- [ ] 照 README 走完登记、看、打回、AI 读回、登记新版、通过、收掉。打开旧版时登记新版，确认提示和跳转出现。按浏览器返回键应先关闭从列表打开的详情。
- [ ] 图的左上、右上、左下、右下各点一次，各写一句并保存。用 show 看坐标是否依次接近 (0,0)、(1,0)、(0,1)、(1,1)，像素宽高是否对应正向画面。拉窄窗口再试一次，黑边不计入。放大后再画框，检查两个端点。
- [ ] 视频输入 1:05.250，回车检查位置。播放中打第一个字，再等几秒继续写，确认批注时间锁在第一个字。试「从这里」「到这里」和暂停点框。等两次轮询，输入和播放位置不应被重置。
- [ ] 写到一半停掉服务。确认顶部显示「连不上」，再打几个字，赶在 1.5 秒内关页。重启服务，用原地址重开，确认字还在、未存数归零，定稿前 list 不泄露正文。另试断线点通过和打回，恢复后各只记一次。
- [ ] 同时开两扇窗口改同一段，确认冲突时展示两份字。选本地后继续改字、删字、保存，核对 show 与输入一致。再做一遍选服务端，确认放弃的字不再出现。
- [ ] 冲突后不选，接着写三段，每段停两秒以上：只有一个冲突框，里面是最新的全文。点「通过」，按钮旁边写明没提交上，结论没变。选「采用本地修改，并提交「通过」」，一次就清完，存下的是最新的字。
- [ ] 窗口一写好存上，不再动；窗口二改同一段并存上。窗口一点「打回」：冲突框里两份字都在。采用后存下的是窗口一屏幕上的字。
- [ ] 冲突没选就关掉窗口，重新打开这一件：输入框里是没存上的字，接着写仍只有一个冲突框。
- [ ] 贴超过 10 万字再点「通过」：按钮旁边写明没提交上。改短后自动存上，再点「通过」生效，全程没有版本冲突。
- [ ] 打开旧版，点「查看新版」，再点「返回列表」，回到的是列表。
- [ ] AI 读回后，在页面上再存一条批注，然后用先前读到的号跑 done --revision：应被拒绝，这一件仍在 list 里。重新读，用新号能收掉。再写一段只留作草稿，done 能收掉并说明有草稿；保存后这一件重新出现。
- [ ] 不设 language，分别用中文和英文浏览器打开，按钮跟着变。设成 zh 或 en 后重启，两个浏览器都用设的那种。
- [ ] 画一个点不写字，点「通过」：弹出提醒，标记还在，结论没变。写一句或点「撤销」后能提交。打开带子文件夹的文件夹，页面上有说明。
- [ ] 登记一份带声音的问卷：推荐的排第一，声音不自己响。答到一半关掉再打开，答案还在。最后一张卡列出全部答案，没答的标着「没答」。交卷后问卷旁边出现两个答案文件，内容和页面一致。改一题再交，文件跟着变。窄窗口里再看一遍。
- [ ] 在一个不要紧的会话里配好 README 里的 SessionEnd 钩子，让 AI 说几句再清空。列表里出现一件「最后的话」，最后一句在里面。说完立刻清空再试一次，看有没有漏。

These checks require a browser. Repeat them after changing the page. The end of this file says what has not been checked by hand. Use a separate data home, one browser profile and a silent video over 66 seconds long.

- [ ] Follow the full README round trip. Register a new version while viewing the old one and check the banner and jump. Browser Back from an item opened in the queue returns to the queue.
- [ ] Mark and label each image corner. Save and check show for normalized coordinates near (0,0), (1,0), (0,1), (1,1) and oriented pixel dimensions. Repeat at narrow width excluding black bars. Zoom and check both box corners.
- [ ] Seek to 1:05.250 with Enter. Type while playing, wait, then continue. Verify first-character time locking, interval buttons and paused marks. Two polls should leave typing and playback intact.
- [ ] Stop the service mid-edit. Check the disconnected banner, type more and close within 1.5 seconds. Restart and reopen the same address. Check recovery, automatic retry and draft privacy. Repeat for offline approval and return, checking each is recorded once.
- [ ] Edit one paragraph in two windows. Compare both copies, keep local, edit again, delete characters and save. Verify show matches. Repeat keeping the server version and check discarded words stay gone.
- [ ] Leave a conflict open and type three more passages, pausing over two seconds after each. There is one box with the latest full text. Approve says beside the buttons that it was not submitted and the decision is unchanged. Apply local edits and submit “Approve” settles everything at once with the latest text.
- [ ] Save text in window one and leave it. Change the same paragraph in window two and let it save. Return from window one: the box shows both copies, and applying stores what window one shows.
- [ ] Close the window with the conflict open and reopen the item. The unsaved words are in the editor, and further typing still gives one box.
- [ ] Paste over 100,000 characters and click Approve. The message beside the buttons says it was not submitted. Shorten the text: it saves by itself, Approve works, and no conflict appears.
- [ ] Open an old version, choose View new version, then Back to queue. The queue opens.
- [ ] After reading the comments, save another one on the page, then run done --revision with the revision read earlier. It is refused and the item stays in list. Read again: the new revision closes it. With only a draft added, done succeeds and mentions the draft, and saving it brings the item back.
- [ ] Without a language setting, open the page in a Chinese and an English browser. The buttons follow. Set zh or en, restart, and both browsers use it.
- [ ] Draw a point without words and click Approve. A reminder appears, the mark stays and the decision is unchanged. After writing a comment or clicking Undo it can be submitted. A folder with subfolders shows a notice.
- [ ] Register a survey with sound. The recommended option comes first and nothing plays by itself. Close it half-way and reopen: the answers are still there. The last card lists all answers and marks open ones. Handing in creates two answer files next to the survey that match the page. Change one answer, hand in again and check the files. Repeat at narrow width.
- [ ] In a session that does not matter, set up the SessionEnd hook from the README, let the assistant say something and clear. One item with the tag Last words appears and contains the last sentence. Repeat with a clear right after the answer and check whether anything is missing.

## 没手工验过的 / Not checked by hand

1.2.0 新加的「最后的话」没有手工走过，钩子没在真的清空里试过。

The last words check that is new in version 1.2.0 has not been done by hand. The hook has not been tried with a real clear.

1.1.0 只手工走过问卷那一条，用的是静音的声音文件，没点播放，也没在真手机上试。其余各条仍如下面所说。

For version 1.1.0 only the survey check was done by hand, with a silent sound file that was not played, and not on a real phone. For all other checks the following still applies.

1.0.3 没有在真浏览器里走过这张单子，这一版的改动（done、语言、空标记提醒、子文件夹说明、换记录文件后留下的字）只过了自动测试；图的四角、窄窗口、放大后画框、播放中锁时间和整轮 README 流程也没有手工验过。

Version 1.0.3 has not been taken through this list in a real browser. Its changes (done, language, reminder for empty marks, subfolder notice, text kept after the log is replaced) only passed automated tests. Image corners, narrow width, boxes on a zoomed image, time locking during playback and the full README round have not been checked by hand either.
