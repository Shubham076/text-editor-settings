# Inline notes

The text packages write beside the code, at the end of a line:

| Note | Package | Scope |
| :--- | :--- | :--- |
| Inline values while stopped (`count = 3, name = "x"`) | Debugger | `markup.inline-note.debugger.value` |
| Why the debugger stopped (`Stopped: breakpoint`) | Debugger | `markup.inline-note.debugger.stopped` |
| Inline blame of the caret's line | Git | `markup.inline-note.git.blame` |

They are styled from two places and nowhere else. No package has settings of its own for this.

## Font: Sublime preferences

In `Preferences.sublime-settings` (Preferences > Settings):

```jsonc
{
	// font family of every inline note
	"inline_note.font_face": "JetBrains Mono",

	// font size of every inline note, in pixels
	"inline_note.font_size": 15,
}
```

Both are optional. They can also be set for one project (`"settings"` of the
`.sublime-project`) or one syntax, like any other preference.

## Colour and style: the colour scheme

A rule for the scope `markup.inline-note` styles every note at once. A rule for one of the
scopes in the table above styles that note alone and wins over the general one.

```jsonc
"rules": [
	// every note: grey
	{"scope": "markup.inline-note", "foreground": "#808080"},

	// the inline values alone: brown and italic
	{"scope": "markup.inline-note.debugger.value", "foreground": "#8a6d3b", "font_style": "italic"},

	// the blame alone: fainter (the last two digits are the opacity)
	{"scope": "markup.inline-note.git.blame", "foreground": "#80808099"},
]
```

- `foreground` is the colour. An eight digit colour (`#rrggbbaa`) is how a note is faded.
- `font_style` is `"italic"`, `"bold"` or `"bold italic"`. Leave it out for the style of the file.
- `background` and the other keys of a rule are not read.

To change a scheme you did not write, put the rules in an override: a file of the same name
in `Packages/User/`, with only `"rules"` in it.

## Defaults

What nothing sets is the editor's:

| | Default |
| :--- | :--- |
| Font family | `font_face` of the file |
| Font size | inline values 90% of the file's, the stopped note 85%, the blame 100% |
| Style | normal |
| Colour | the text colour of the scheme, faded: values 0.75, stopped note 0.85, blame 0.45 |

The fade applies only to this fallback. A colour from the scheme is drawn as the scheme has it.

## Blame and the debugger

There is no inline blame in a window while the Debugger has a session in it: the Debugger
writes at the end of lines too, and the two would run into each other. The blame is back with
the next move of the caret once the session has ended.

The Git package asks the Debugger, when it is loaded, through its api:

```python
api = sys.modules.get("Debugger.modules.api")
debugging = bool(api and api.active_session_count(window))   # no window: every window
```

## Themes in this repo

The schemes in [`../color-schemes`](../color-schemes) and the two full Monokai Pro schemes in
[`../themes`](../themes) have the rules: notes in the colour of comments, the stopped note in
the text colour because it sits on the highlight of the stopped line.

[`jetbrains/intellij_to_sublime_json.py`](../../jetbrains/intellij_to_sublime_json.py) writes
them into every scheme it converts, as the variable `inline_note_color` and two rules. It uses
the IntelliJ theme's own colour for such text when it has one (`DEBUGGER_INLINED_VALUES`,
`INLAY_TEXT_WITHOUT_BACKGROUND`, `INLINE_PARAMETER_HINT`, with its `FONT_TYPE` as the style),
else the colour of its comments.

## For a package that adds a note

Read the colour and style with `view.style_for_scope("markup.inline-note.<package>.<note>")`
and the font with `view.settings().get("inline_note.font_face")` / `"inline_note.font_size"`.

Sublime answers `style_for_scope` for a scope no rule is about as well, with the text colour.
A rule is there only when `source_line` in the answer is 0 or more. See
`Debugger/modules/inline_values.py` (`scheme_style`, `style_css`) and `Git/core/blame.py`
(`note_css`).
