# 改造 review-desk 1.0.3

[English](ADAPTING.md)

## 文件分工

- review_desk.py 解析命令，整理给 AI 看的定稿。server.py 管本机 HTTP、来源校验、文件分块和 Range。
- storage.py 集中管配置、路径、指纹、锁、校验和事件回放。Store.write 在锁内核对当前状态，追加并刷盘后返回。apply_event 重建每件的状态。done 要带读到的 revision，之后又有定稿（`settled`）就拒绝，草稿不算。草稿里值为 null 的条目会在定稿时移除。每次定稿的快照都在事件日志里。op 为 `lost` 的是手工写的占位行，只把已登记的每一件的 revision 加一个大数（`REPAIRED`），让之前的号失效。check_event 拒绝不是这个程序写出来的记录，torn 认出没写完的一行，下一次写入会用制表符加换行给它收尾（`ABANDONED`），和写完整的记录区分开。页面提交时带着这一件的 `key`，因为换了记录文件后编号会从头来。
- web/index.html 是页面骨架。web/app.js 管列表、预览、编辑、浏览器暂存和补发。enqueue、reject、resolve 保证每个窗口每件最多一条被拒的提交，后写的字并进去。web/strings.js 集中放页面的中英文，命令行里有中英文的提示在 review_desk.py 的 MESSAGES。web/style.css 管布局。
- tests/test_desk.py 用临时数据、子进程和本机回环端口。tests/page_checks.js 用 Node.js 和一个很小的假浏览器环境跑 web/app.js。MANUAL.md 是浏览器手工验收单。

## 常改的地方

1. 把 config.example.json 复制到数据目录并改名为 config.json，在 projects 和 members 里按名字编辑。例如在 projects 下写 `"项目 A": {"color":"#31657a","root":"D:/项目 A"}`。只有项目能写 root，填绝对路径。未配置的名字用默认颜色。改完重启服务。
2. 加文件后缀要改 storage.py 的 TYPES 和 server.py 的 MIME，核对 resolve_asset 的允许范围。增加类别还要改 web/app.js 的 asset 预览。能执行脚本的格式只走内容端口。补类型和隔离测试。
3. 加结论要一起改 Handler.post、Store.write、check_event 的动作校验、apply_event、命令行筛选、页面筛选和按钮、两份语言词条和测试。保留旧事件的含义。
4. 项目、成员颜色用配置里的六位十六进制色值。管理台配色改 web/style.css 的 --accent 和各组件规则。

## 不能动的几条

AI 命令只读定稿批注正文。修改、撤销都只追加记录。被看的网页要独立来源并保留沙箱。不能加替人通过的命令。

## 你可以自己加

遵守同样隔离规则的其他文件预览。