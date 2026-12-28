# review-desk 1.2.0

**Your AI keeps handing you things to check: images, videos, pages, drafts, questions. They end up scattered across folders and chat. review-desk puts them in one browser page for you, and the AI reads back your comments and decisions.**

Needs Python 3.9+ (standard library only, nothing to install) and a browser · [中文版](README.zh-CN.md) · [Adapting](docs/ADAPTING.md) · [Reviewing covers](docs/COVER_REVIEW.md) · [Manual checks](docs/MANUAL.md)

Queue local images, video, sound, text, folders, web pages, HTTP(S) links and surveys. A person reviews them in a browser. An assistant reads finalized comments and decisions from the command line. Assets stay where they are. The desk never edits or copies them. The only files it writes beside them are the answers to a survey.

We use this review workflow ourselves and have put it on GitHub for anyone who finds it useful. Maintenance is occasional. We do not accept pull requests. This implementation is new and has not seen long-term use by us.

## Run

Download the repository, enter its directory and use Python 3.9+ with the standard library. No installation, build or package manager is needed. Use your interpreter name in place of python. Run `python -B review_desk.py demo` for an isolated temporary desk. It picks idle ports, so it can run beside the regular service. Stop it with Ctrl+C. Open the printed address manually. The page is in Chinese in a Chinese browser and in English in any other, unless you set a language.

## One round

Use two terminals and your own existing files. The examples assume an empty desk. Substitute the IDs actually returned by add.

```sh
python -B review_desk.py serve
```

```sh
python -B review_desk.py add "art v1.png" --title "Cover" --project "项目 A" --by "成员 1" --ask "Check the margins"
```

Open http://127.0.0.1:8765/ and select R-1. Choose Point and click the image, or choose Box and drag. Write a comment and click Return. The reviewer can also write one overall comment. Return requires a nonblank comment. A point, box or time without words stops the submission until you write something or click Undo.

```sh
python -B review_desk.py list --json
python -B review_desk.py show R-1
python -B review_desk.py events R-1 --after 0
```

Note the `revision` that list or show printed with the comments. Make the correction in a new file, then register it. Replace 2 with the revision you noted.

```sh
python -B review_desk.py add "art v2.png" --title "Cover v2" --prev R-1
python -B review_desk.py done R-1 --revision 2
```

The project, contributor and question carry forward unless overridden. Open R-2, check the earlier comments and click Approve. Read and close the result, again with the revision you read.

```sh
python -B review_desk.py list
python -B review_desk.py done R-2 --revision 1
```

If comments or a decision were finalized after the revision you give, done refuses and leaves the item in the list. Read it again with show, handle what is new, then use the new revision. Do not look up a fresh revision just to get past the refusal. Drafts do not block done. Its result mentions a remaining draft, and the item returns to the list once that draft is finalized.

add prints `warnings` when the page cannot display a file type or when a folder has subfolders. Only the first level of a folder is listed.

All commands accept `--json`. Default output is indented JSON. Commands work without serve. The default list shows unhandled feedback, with a flag for drafts. Newly finalized comments or decisions reopen handled feedback, drafts alone do not. A decision that was taken back is listed too. Use `list --pending` for undecided items, `list --all` for all listed items, and `withdraw R-1 --reason "Duplicate"` to remove an item from lists. Records remain available by ID. Only explicit prev links form a chain. Each positioned or file comment has a short number counted from 1 within its item, shown on the page and as `no` in list and show. Removed numbers are not reused. The overall comment has none.

Typing saves locally immediately and queues a draft after about 1.5 seconds. Save comments, Approve and Return finalize all drafts for that item. Time uses m:ss.mmm, for example 1:05.250. Pause video to mark the picture. Inputs lock a timestamp at the first character. Conflicts are checked across the entire item. Compare both versions before choosing. Until you choose, further edits join the same conflict box, and Save, Approve or Return says beside the buttons that it was not submitted. Text over 100,000 characters stays in the browser until shortened. Reopen the same browser profile and address to retry interrupted submissions. If the ID has come to mean another item, because the log was replaced, the unsent text stays in a box on the page and is never submitted to the new item. The same happens to text left unsent by a version before 1.0.3, even if the log is the same: copy it from the box and enter it again. Keep browser storage enabled and avoid clearing it while work is pending.

## Surveys

When an assistant needs several decisions, a survey is quicker to answer than a page of text. Each question is one card with big buttons. The recommended option comes first. The reviewer picks one or several options, writes in their own words, or both.

Save this as `questions.json`. [examples/survey.json](examples/survey.json) is a longer sample, and the demo contains it.

```json
{
  "format": "review-desk-survey-v1",
  "intro": "One question about a picnic.",
  "questions": [
    {
      "id": "place",
      "text": "Where should the picnic be?",
      "type": "single",
      "options": [
        {"key": "A", "text": "The park", "detail": "Ten minutes on foot"},
        {"key": "B", "text": "The lake"}
      ],
      "recommend": ["A"],
      "reason": "Everyone can get there.",
      "audio": "clips/place.mp3"
    }
  ]
}
```

```sh
python -B review_desk.py add questions.json --title "Picnic" --ask "Answer what you can"
```

- `type` is `single`, `multi` or `text`. A text question has no options. `id` uses letters, digits, `-` and `_`, and is different for each question.
- Optional: `intro`, `detail` (on questions and options), `recommend` with `reason`, and `audio`.
- `audio` is a sound file you made yourself, for example the question read aloud, given relative to the survey file. The page shows a player and never starts it by itself. If you read the options aloud, read the recommended ones first, as the page shows them.
- add refuses a survey with a mistake and names the question. Unknown fields and missing sound files are listed in `warnings`.

Answers are kept as a draft while the reviewer works, so a half-finished survey can be closed and continued later. The last card lists every answer. Hand in finalizes them. Questions may be left open and are then marked as not answered. Changing an answer and handing in again replaces the result.

Handing in writes two files next to the survey: `questions_answers.json` for programs and `questions_answers.md` for people. A file of that name that is not an answer file is never overwritten. The answers are also in the log and appear in list and show. If the files could not be written, the page says why. Then run:

```sh
python -B review_desk.py answers R-1
```

The questions are stored in the log at registration, so answers always belong to the wording that was shown. After changing the file, register it again with `--prev`. Both registrations write to the same answer files, and the last one handed in wins. Use a new file name to keep both. Sound files are not copied. Leave them where they are until the survey is answered.

## Last words

When a Claude Code session is cleared, above all by an automatic routine, its last message can disappear before you have read it. `last-words` copies the last messages from the session transcript word for word and puts them on the desk as one item with the tag "Last words". Read it whenever you like and click Approve.

```sh
python -B review_desk.py last-words
python -B review_desk.py last-words --count 5 --project "Project A" --by "Claude"
python -B review_desk.py last-words --session SESSION_ID
python -B review_desk.py last-words --transcript "/path/to/session.jsonl"
```

- Run it once before the clear. Inside Claude Code the first form finds the current session by itself, through the variable `CLAUDE_CODE_SESSION_ID` that Claude Code sets for its commands. Without it, name the session or the file. The command never picks the newest transcript, because that may belong to another session.
- `--count` is the number of messages, 1 to 100. The default is `last_words` in config.json, or 3. If the assistant wrote more than that after your last prompt, a warning says so, also in the copy itself.
- Only text written for you is copied, without your own words, tool calls, tool results, thinking and subagents.
- Running it twice registers the same words only once.
- The assistant should run it after it has written everything it wants to tell you. Words written later are not in the copy.

To have it run on every clear, add this hook to `~/.claude/settings.json`. Replace <FOLDER> with the full path of this directory, with forward slashes, and `python` with your interpreter if needed.

```json
{
  "hooks": {
    "SessionEnd": [
      {
        "matcher": "clear",
        "hooks": [
          {
            "type": "command",
            "command": "python",
            "args": ["-B", "<FOLDER>/review_desk.py", "last-words", "--hook"],
            "timeout": 30
          }
        ]
      }
    ]
  }
}
```

Keep the `timeout`. Without it Claude Code stops SessionEnd hooks after 1.5 seconds. The hook cannot stop a clear. If it fails, Claude Code shows the reason, and the transcript normally still exists, so you can run the command with `--session` afterwards.

Limits:

- The hook was tested with the input that the Claude Code documentation describes, not with a real clear. Try it once in a session that does not matter before you rely on it. The command itself was run on one real transcript of Claude Code 2.1.355.
- It copies what the transcript file contains. Claude Code writes that file with a delay, so a clear that follows immediately may miss the very last message. In our one try, a short interim message between two tool calls was not in the file at all.
- The format of transcripts is private to Claude Code and may change. If no messages are recognized, the command stops with an error instead of registering an empty item.
- The copies are plaintext files in `last-words` in the data directory. They are not removed automatically.

## Prompt for an assistant

Replace <FOLDER> with the full path of this directory.

> The program is at <FOLDER>/review_desk.py. Run it from any directory with python -B "<FOLDER>/review_desk.py" followed by a command. Register completed work with add and a title. Read finalized feedback with list --json and remember the revision of each item you read. Refer to comments by item ID and no. After revising, register a new file with add --prev and the previous ID, then use done with the handled ID and --revision followed by the revision you read. If done refuses, new feedback has arrived: read the item again with show, handle it, then use done with the revision shown there. Leave comments and decisions to the reviewer. If you need several decisions at once, register a survey as described under Surveys in the README and read `answers` with list --json after it was handed in. Never answer it yourself. Before a session is cleared, write everything the reviewer should know, then run last-words once.

## Storage and limits

Data lives in ~/.review-desk unless REVIEW_DESK_HOME points elsewhere. Copy config.example.json to config.json there to customize ports, language, colors and names. `last_words` is the number of messages that last-words copies. Set language to `en` or `zh` to fix it for the page and for the command notices about drafts, changed files and file types. Errors and warnings about references in a web page are always in English. With `auto`, or without the setting, the page follows the browser (Chinese for Chinese browsers, otherwise English) and all command output is in English. The demo uses your language setting too. Restart after editing. An optional absolute root on a project makes new paths within it relative. Update that root after moving the project. The default configuration is used when the file is absent. The append-only events.jsonl contains **plaintext user comments, drafts, surveys with their answers and file locations**. Answer files and copied last words are plaintext too. For a folder or a web page it holds one checksum of all files, not their names; records made before 1.0.3 may still contain the names of files next to a page. Warnings about references in a page leave out login data and everything after `?` or `#`. Secrets in the path itself are not recognized. Records made by earlier builds may still contain login data and queries in the file. The commands leave them out where they can recognize them, but a piece of a `srcset` address that was split at a comma may still be printed. A link you register yourself is kept in full. Back it up privately. The lock file coordinates writers. Pending browser data is also plaintext.

Only loopback is supported. Ports default to 8765 and 8766. **A reviewed web page can access the network and read its whole served folder**, including sibling files. Use a dedicated folder and never register untrusted pages. The same caution applies to SVG and folders. Isolation prevents a reviewed page from approving work through the desk. It cannot stop local programs. An assistant with filesystem access can edit the log directly. There are no accounts, multi-user permissions or automatic verdicts.

The desk downloads no dependencies. Opening links or embedded pages can contact external sites. Some sites refuse embedding. Use the separate link if the frame is blank or blocked. Playback and formats depend on the browser. Static reference checks cannot detect every dynamically loaded asset. Files over 50 MiB and directory entries use size and modification time, so changes preserving both may be missed. Large directories can slow polling.

For phone viewing, set up your own password-protected forwarding and never expose the ports publicly. The page also works over plain http, but use https, otherwise the password and comments travel unencrypted. Images, video and audio can be viewed. Web previews on the separate port are desktop-only. To write comments the forwarder must support submissions and correctly relay the local Host and Origin after authenticating and validating the incoming origin.

## Repairing the log

An interrupted write at the end, recognizable as the beginning of the next record, is skipped and work continues, also when the write after it is interrupted too. If another line is damaged, including a complete last line, a line does not hold a valid record, or the whole file is unreadable, the desk stops reading and writing instead of guessing. The page and the commands name the first bad line. This check is not complete. Damage that still reads as a valid record, such as a changed letter in a comment or a missing field that the desk does not check, is not detected. Damage at the end of the file that looks like an unfinished record is skipped like one, and that change is lost without a stop. Keep backups. Edits typed meanwhile wait in the browser.

1. Stop the service and copy events.jsonl somewhere safe.
2. If you have a backup containing that line, put the original line back. Lines carry consecutive numbers in `number`.
3. Otherwise look at what is left of the line. If it was a draft, comment, decision, done or withdraw, replace the whole line with `{"number":10,"op":"lost"}`, using the missing number. Only that one change is lost. Later saved comments and decisions are complete in their own lines. If that line introduced a comment, short numbers in that item may shift. The placeholder does not say which item was affected, so the revision of every item registered before it jumps up by 1000000 and revisions noted before the repair no longer work. If the next line carries the same number as the damaged one, delete the damaged line instead.
4. If it was a registration (`"op": "add"`), complete the line by hand from its remains, using a neighboring add line as a model. A placeholder does not work here, because later lines refer to that item.
5. Save as UTF-8, run `list --all`, then start the service.
6. Read items again with list or show before using done. Open items marked as draft in progress and check the words before submitting: if the lost line had finalized or corrected a draft, the older draft is back and would be finalized with the next submission.

If the whole file is unreadable, restore a backup. Forget the revisions noted before that and read the items again, because the same numbers are given out a second time. Moving the file away starts an empty desk that numbers from R-1 again.

## Verification

Run `python -B -m unittest discover -s tests -v`. If Node.js is installed, the suite also exercises the logic of web/app.js; otherwise those tests are skipped. Version 1.2.0 was tested on Windows with Python 3.11, 3.13 and 3.14. Its new tag was only checked with the Node.js tests, not in a real browser. Version 1.1.0 was tested on Windows with Python 3.11, 3.13 and 3.14, its page logic with 3.14 only. One survey was also answered by hand in one Chromium-based browser, at desktop size and at an emulated phone size. Version 1.0.3 was tested on Windows with Python 3.11, 3.13 and 3.14, and its page changes only with the Node.js tests, not in a real browser. Earlier versions were tested on Windows with Python 3.11 to 3.14. Their browser interaction was tested on Windows in one Chromium-based browser only, not in Chrome, Edge, Firefox or Safari themselves, and not on a phone. macOS, Linux, Python 3.9 and 3.10 are untested. See the manual checklist above.

## Changes

**1.2.0**

- Last words: the new command `last-words` puts the last messages of a Claude Code session on the desk before it is cleared. New optional setting `last_words`.
- Existing logs work as before. Version 1.1.0 can still read a log with such items and shows them without the tag. If you add `last_words` to config.json, remove it before going back.

**1.1.0**

- Surveys: one question per card, with recommendations, free text, optional sound and answer files next to the survey. New command `answers`.
- Added [a guide to reviewing covers](docs/COVER_REVIEW.md).
- Existing logs work as before. Once a survey is registered, version 1.0.3 and earlier stop on that log as damaged. Keep a backup if you may want to go back.

**1.0.3**

- done requires `--revision` and refuses to close an item that received newer finalized comments or decisions.
- Without a language setting, the page follows the browser and command messages are in English. The demo does the same. Reload pages that were open before upgrading.
- Submitting with a point, box or time that has no words is stopped with a reminder instead of dropping the mark.
- The page and add report subfolders that are not listed.
- add warns about file types the page cannot display.
- Registering a page no longer opens network addresses written in it, and no longer stores the names of the files next to it.
- Unsent work in the browser belongs to one registered item. After the log is replaced it is no longer submitted to a new item with the same ID.
- Reopening a page right after typing and deciding at once no longer causes a conflict with your own draft.
- Lines that are not valid records stop the desk instead of being shown as results or skipped.
- After a repair with a placeholder, revisions noted earlier are refused for items registered before it, also when the repair brings back older feedback. Items registered after it are not affected, and their old revisions still work.
- A write interrupted while continuing after an earlier interrupted one no longer stops the desk. This holds only if this version did the continuing. A file that an older version left interrupted twice still stops it and needs the repair steps above.
- Warnings about references in a page no longer contain login data, queries or fragments.
- A draft alone no longer reopens a closed item, and taking a decision back shows the item in list.
- Added .gitignore.

## License

MIT © LICHAOWU. See [LICENSE](LICENSE).