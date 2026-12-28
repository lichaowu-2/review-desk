# Adapting review-desk 1.2.0

[中文版](ADAPTING.zh-CN.md)

## File map

- review_desk.py parses commands and prepares finalized CLI views. server.py handles loopback HTTP, origin checks, content streaming and byte ranges.
- storage.py owns configuration, paths, fingerprints, locking, validation and event replay. Store.write checks the current state while locked and flushes a new event before returning. apply_event reconstructs each item. The done command names the revision that was read and is refused if anything was finalized after it (`settled`). Drafts do not count. A null draft removes a note on publication. Every published snapshot is part of the event log. An event with op `lost` is a hand-written placeholder. It only raises the revision of every item registered so far by a large step (`REPAIRED`), so that earlier revisions are refused. check_event refuses records this program does not write, and torn recognizes an interrupted write. The next write closes such a line with a tab and a line break (`ABANDONED`), which tells it from a complete record. Page submissions carry the `key` of the item, because IDs start again in a new log.
- survey.py holds the survey format: check refuses a bad file, validate checks one answer, export writes the two answer files. The questions are copied into the registration event. An answer is an ordinary note with the key `q-` plus the question ID and an optional `choice` list, so drafts, conflicts and offline work are the same as for comments. The action `answer` finalizes a survey, and other decisions are refused for it. In web/app.js, cards draws the questions.
- last_words.py copies the last messages of a Claude Code session: transcript finds the file, backwards reads it from the end, collect picks the messages, register writes the copy and registers it. The item is an ordinary text file with the optional field `origin`, from which web/app.js draws the tag.
- web/index.html is the shell. web/app.js renders the queue, viewers and editor, stores pending changes locally and retries them. enqueue, reject and resolve keep one refused submission per item and window, and later edits join it. web/strings.js contains both page languages. MESSAGES in review_desk.py holds the translated command notices. web/style.css controls layout.
- tests/test_desk.py uses temporary data, subprocesses and loopback ports. tests/page_checks.js runs web/app.js in Node.js with a small stand-in for the browser. MANUAL.md covers browser behavior.

## Common changes

1. Copy config.example.json to the data directory as config.json. Edit projects and members by name. For example, use `"Project A": {"color":"#31657a","root":"D:/Project A"}` under projects. Only projects take a root. Use an absolute path. Unknown names get a fallback color. Restart the service.
2. To recognize a new file extension, edit TYPES in storage.py and MIME in server.py. Check the allowlist in resolve_asset. Add a viewer in asset in web/app.js for a new category. Serve active formats on the content port only. Add type and isolation tests.
3. For another decision, update the action checks in Handler.post, Store.write and check_event, apply_event, the CLI filters, the decision selector and buttons, both dictionaries and tests. Keep old event meanings stable.
4. Change project/member colors in configuration with six-digit hex colors. Change --accent and component rules in web/style.css for the desk itself.

## Changing question types

The types are `single`, `multi` and `text`. To add one, for example a scale from 1 to 5:

1. If options are enough, you need no new type. A scale is a `single` with the options 1 to 5.
2. Otherwise add the name to QUESTION_TYPES in survey.py and any new field to FIELDS. Let check refuse surveys that the page could not show. New fields on existing types must be optional, because check also reads the surveys already in the log.
3. Decide how an answer is stored. `text` and `choice` need no change. For another field, extend validate in survey.py, the empty test in merged in storage.py, and answer, answerText and submit in web/app.js, otherwise an answer without words is dropped.
4. Draw it in question inside cards in web/app.js. Call answer with the ID and the changed fields. That stores the draft.
5. Add it to answers and readable in survey.py, so that both answer files contain it.
6. Add tests to SurveyTest and a scenario to tests/page_checks.js. Describe the type in both README files.

Keep the meaning of existing fields. For an incompatible format use a new name in FORMAT and keep reading the old one, because old logs contain it.

## Changing last words

- Another number of messages: set `last_words` in config.json, or pass `--count`.
- Another assistant program: replace transcript and collect in last_words.py. collect returns the messages oldest first, each with `time` (ISO 8601 with offset, or None) and `texts`, plus `partial`, `skipped` and `folder`. The rest stays as it is.
- Transcripts of a new Claude Code version: the fields read are `type`, `message.id`, `message.content`, `message.model`, `timestamp`, `uuid`, `cwd`, `origin.kind`, `isSidechain`, `isMeta` and `isApiErrorMessage`. Put a shortened sample of the new format into LastWordsTest first.
- Another moment: any Claude Code hook that supplies `transcript_path` works with `--hook`. A Stop hook runs after every answer and would register an item each time.
- An automatic clear of your own: run last-words first, check that it exits with 0 and prints an `id`, and only then clear. An `id` of null means there was nothing to copy.
- Keep three things: never guess which session is meant, say it when words are missing, and write the copy before registering it, so that it survives a damaged log.

## Invariants

AI commands expose only finalized comment bodies. Keep every edit and undo append-only. Preserve the separate origin and sandbox for reviewed pages. Never add a command that approves or answers a survey for a person. Sound never starts by itself. Answer files never replace files the desk did not write.

## You can add yourself

Additional file viewers that preserve the same isolation rules.