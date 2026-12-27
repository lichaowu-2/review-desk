# Adapting review-desk 1.0.3

[中文版](ADAPTING.zh-CN.md)

## File map

- review_desk.py parses commands and prepares finalized CLI views. server.py handles loopback HTTP, origin checks, content streaming and byte ranges.
- storage.py owns configuration, paths, fingerprints, locking, validation and event replay. Store.write checks the current state while locked and flushes a new event before returning. apply_event reconstructs each item. The done command names the revision that was read and is refused if anything was finalized after it (`settled`). Drafts do not count. A null draft removes a note on publication. Every published snapshot is part of the event log. An event with op `lost` is a hand-written placeholder. It only raises the revision of every item registered so far by a large step (`REPAIRED`), so that earlier revisions are refused. check_event refuses records this program does not write, and torn recognizes an interrupted write. The next write closes such a line with a tab and a line break (`ABANDONED`), which tells it from a complete record. Page submissions carry the `key` of the item, because IDs start again in a new log.
- web/index.html is the shell. web/app.js renders the queue, viewers and editor, stores pending changes locally and retries them. enqueue, reject and resolve keep one refused submission per item and window, and later edits join it. web/strings.js contains both page languages. MESSAGES in review_desk.py holds the translated command notices. web/style.css controls layout.
- tests/test_desk.py uses temporary data, subprocesses and loopback ports. tests/page_checks.js runs web/app.js in Node.js with a small stand-in for the browser. MANUAL.md covers browser behavior.

## Common changes

1. Copy config.example.json to the data directory as config.json. Edit projects and members by name. For example, use `"Project A": {"color":"#31657a","root":"D:/Project A"}` under projects. Only projects take a root. Use an absolute path. Unknown names get a fallback color. Restart the service.
2. To recognize a new file extension, edit TYPES in storage.py and MIME in server.py. Check the allowlist in resolve_asset. Add a viewer in asset in web/app.js for a new category. Serve active formats on the content port only. Add type and isolation tests.
3. For another decision, update the action checks in Handler.post, Store.write and check_event, apply_event, the CLI filters, the decision selector and buttons, both dictionaries and tests. Keep old event meanings stable.
4. Change project/member colors in configuration with six-digit hex colors. Change --accent and component rules in web/style.css for the desk itself.

## Invariants

AI commands expose only finalized comment bodies. Keep every edit and undo append-only. Preserve the separate origin and sandbox for reviewed pages. Never add a command that approves for a person.

## You can add yourself

Additional file viewers that preserve the same isolation rules.