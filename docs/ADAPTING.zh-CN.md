# 改造 review-desk 1.2.0

[English](ADAPTING.md)

## 文件分工

- review_desk.py 解析命令，整理给 AI 看的定稿。server.py 管本机 HTTP、来源校验、文件分块和 Range。
- storage.py 集中管配置、路径、指纹、锁、校验和事件回放。Store.write 在锁内核对当前状态，追加并刷盘后返回。apply_event 重建每件的状态。done 要带读到的 revision，之后又有定稿（`settled`）就拒绝，草稿不算。草稿里值为 null 的条目会在定稿时移除。每次定稿的快照都在事件日志里。op 为 `lost` 的是手工写的占位行，只把已登记的每一件的 revision 加一个大数（`REPAIRED`），让之前的号失效。check_event 拒绝不是这个程序写出来的记录，torn 认出没写完的一行，下一次写入会用制表符加换行给它收尾（`ABANDONED`），和写完整的记录区分开。页面提交时带着这一件的 `key`，因为换了记录文件后编号会从头来。
- survey.py 管问卷格式：check 拒绝写错的问卷，validate 核对一条答案，export 写出两个答案文件。题目会抄进登记那条记录。答案就是一条普通批注，键是 `q-` 加题目 id，多一个可选的 `choice` 列表，所以草稿、冲突、断线补发都和批注一样。动作 `answer` 让问卷定稿，问卷不接受其他结论。web/app.js 里画题目的是 cards。
- last_words.py 抄 Claude Code 会话的最后几条：transcript 找到文件，backwards 从末尾往前读，collect 挑出消息，register 写好抄件并登记。登记的就是一个普通文本文件，多一个可选字段 `origin`，web/app.js 靠它画标签。
- web/index.html 是页面骨架。web/app.js 管列表、预览、编辑、浏览器暂存和补发。enqueue、reject、resolve 保证每个窗口每件最多一条被拒的提交，后写的字并进去。web/strings.js 集中放页面的中英文，命令行里有中英文的提示在 review_desk.py 的 MESSAGES。web/style.css 管布局。
- tests/test_desk.py 用临时数据、子进程和本机回环端口。tests/page_checks.js 用 Node.js 和一个很小的假浏览器环境跑 web/app.js。MANUAL.md 是浏览器手工验收单。

## 常改的地方

1. 把 config.example.json 复制到数据目录并改名为 config.json，在 projects 和 members 里按名字编辑。例如在 projects 下写 `"项目 A": {"color":"#31657a","root":"D:/项目 A"}`。只有项目能写 root，填绝对路径。未配置的名字用默认颜色。改完重启服务。
2. 加文件后缀要改 storage.py 的 TYPES 和 server.py 的 MIME，核对 resolve_asset 的允许范围。增加类别还要改 web/app.js 的 asset 预览。能执行脚本的格式只走内容端口。补类型和隔离测试。
3. 加结论要一起改 Handler.post、Store.write、check_event 的动作校验、apply_event、命令行筛选、页面筛选和按钮、两份语言词条和测试。保留旧事件的含义。
4. 项目、成员颜色用配置里的六位十六进制色值。管理台配色改 web/style.css 的 --accent 和各组件规则。

## 改题型

现有 `single`、`multi`、`text` 三种。要加一种，比如 1 到 5 打分：

1. 用选项就能表达的，不用加题型。打分就是选项为 1 到 5 的 `single`。
2. 不够用时，在 survey.py 的 QUESTION_TYPES 里加名字，新字段加进 FIELDS，让 check 拒绝页面显示不了的问卷。给已有题型加字段只能是可不写的，因为 check 也要读记录里已有的旧问卷。
3. 想好答案怎么存。只用 `text` 和 `choice` 的不用改。要存别的字段，得改 survey.py 的 validate、storage.py 的 merged 里判断空答案那句，以及 web/app.js 的 answer、answerText 和 submit，否则没写字的答案会被丢掉。
4. 在 web/app.js 的 cards 里的 question 画出来，改动时用题目 id 和改了的字段调用 answer，草稿就会存上。
5. 在 survey.py 的 answers 和 readable 里加上，两个答案文件才都有。
6. 在 SurveyTest 里补测试，在 tests/page_checks.js 里补一个场景，中英 README 都写上这种题型。

已有字段的意思不要变。格式不兼容时，在 FORMAT 里换个新名字，并保留读旧格式的能力，因为旧记录里有。

## 改最后的话

- 换条数：在 config.json 里设 `last_words`，或者带 `--count`。
- 换成别的 AI 程序：换掉 last_words.py 里的 transcript 和 collect。collect 按从旧到新返回消息，每条有 `time`（带偏移的 ISO 8601，或 None）和 `texts`，另外返回 `partial`、`skipped`、`folder`。其余不用动。
- Claude Code 新版改了记录格式：现在读的字段是 `type`、`message.id`、`message.content`、`message.model`、`timestamp`、`uuid`、`cwd`、`origin.kind`、`isSidechain`、`isMeta`、`isApiErrorMessage`。先把新格式删短的样例放进 LastWordsTest，再改。
- 换个时机：凡是给出 `transcript_path` 的 Claude Code 钩子都能配 `--hook`。Stop 钩子每答完一次就跑，每次都会登记一件。
- 你自己做的自动清空：先跑 last-words，确认退出码是 0、打印出了 `id`，再清空。`id` 是 null 表示没有可抄的。
- 有三点要保住：不猜是哪个会话；少了内容要说出来；先写好抄件再登记，记录文件坏了话也还在。

## 不能动的几条

AI 命令只读定稿批注正文。修改、撤销都只追加记录。被看的网页要独立来源并保留沙箱。不能加替人通过或替人答问卷的命令。声音不能自己响。答案文件不能盖掉不是管理台写的文件。

## 你可以自己加

遵守同样隔离规则的其他文件预览。