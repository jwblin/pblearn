(function () {
  "use strict";

  // ---- static chrome: rail toggle, plan collapse/reopen ----

  var rail = document.getElementById("rail");
  document.getElementById("railToggle").addEventListener("click", function () {
    rail.classList.toggle("expanded");
  });

  var main = document.getElementById("main");
  document.getElementById("planCollapse").addEventListener("click", function () {
    main.classList.add("plan-collapsed");
  });
  document.getElementById("planReopen").addEventListener("click", function () {
    main.classList.remove("plan-collapsed");
  });

  // ---- error banner ----

  var errorBanner = document.getElementById("errorBanner");
  var errorMessage = document.getElementById("errorMessage");

  function showError(message) {
    /* Display a dismissible banner for a rejected API call. */
    errorMessage.textContent = message;
    errorBanner.hidden = false;
  }

  document.getElementById("errorDismiss").addEventListener("click", function () {
    errorBanner.hidden = true;
  });

  // ---- status banner (non-error confirmations, e.g. a saved certificate) ----

  var statusBanner = document.getElementById("statusBanner");
  var statusMessage = document.getElementById("statusMessage");

  function showStatus(message) {
    /* Display a dismissible banner for a non-error confirmation. */
    statusMessage.textContent = message;
    statusBanner.hidden = false;
  }

  document
    .getElementById("statusDismiss")
    .addEventListener("click", function () {
      statusBanner.hidden = true;
    });

  function describeError(err) {
    /* Build a readable message from whatever a rejected API call gave
       us -- shown directly in the banner, since devtools isn't
       reliably reachable on every pywebview backend. */
    if (err && typeof err === "object") {
      var parts = [];
      if (err.name) {
        parts.push(err.name);
      }
      if (err.message) {
        parts.push(err.message);
      }
      if (parts.length) {
        return parts.join(": ");
      }
      try {
        return JSON.stringify(err);
      } catch (e) {
        /* fall through to the generic String() below */
      }
    }
    return String(err);
  }

  var busyCount = 0;

  function withBusyCursor(promise) {
    /* Shows the OS's own native busy/wait cursor for as long as
       `promise` is pending -- opening a locked clone specifically
       (clone.py's derive_key(), 200,000 PBKDF2 iterations) takes
       15-30 seconds with no feedback at all otherwise.

       A counter, not a boolean flag: two calls can genuinely overlap
       (e.g. the no-password auto-unlock on startup racing a fast
       click elsewhere before the UI settles), and a plain boolean
       would let the *second* call's completion clear the busy state
       while the *first*, still-slow one is still running. */
    busyCount++;
    document.body.classList.add("busy");

    return promise.finally(function () {
      busyCount--;
      if (busyCount === 0) {
        document.body.classList.remove("busy");
      }
    });
  }

  function callApi(name) {
    /* Call window.pywebview.api[name](...rest), routing a rejected
       promise into the error banner instead of a silent failure. A
       successful call clears a previously-shown banner on its own --
       the banner means "the last thing you tried failed," so once
       something succeeds, a stale failure shouldn't need a manual
       dismiss to go away.

       Every call is wrapped in withBusyCursor() here, once, rather
       than at each call site -- nearly every real backend call
       (submit, mint_clones, upload_code_handwritten, ...) already
       goes through this one function. */
    var args = Array.prototype.slice.call(arguments, 1);
    return withBusyCursor(
      window.pywebview.api[name]
        .apply(null, args)
        .then(function (result) {
          errorBanner.hidden = true;
          return result;
        })
        .catch(function (err) {
          showError(name + "() failed: " + describeError(err));
          throw err;
        })
    );
  }

  function anySettingsDirty() {
    /* Combined "any settings-modal flag dirty" check, shared by
       syncDirtyState() below and the Exit button's own pre-check
       (see "---- exit ----") -- module settings apply immediately
       (no staging), so they're never part of this. */
    return (
      practiceModeSettingsDirty ||
      masterySettingsDirty ||
      mcRandomizeSettingsDirty ||
      learnMoreSettingsDirty ||
      codeSettingsDirty ||
      minSimilaritySettingsDirty ||
      typeMixSettingsDirty
    );
  }

  function syncDirtyState() {
    /* Mirror answerDirty/anySettingsDirty() into the Python side
       (Api.dirty_answer/dirty_module_settings) so
       window.events.closing's handler -- which runs on the GUI
       thread, for the native close button -- can check them without
       calling back into JS itself, which would risk a deadlock from
       inside that handler. See wiki/architecture/gui.md for why.
       Fire-and-forget: a failure here would only mean an exit-time
       confirm is missed, not shown wrongly, so it's not routed
       through callApi's error banner. */
    if (window.pywebview && window.pywebview.api) {
      window.pywebview.api
        .set_dirty_state(answerDirty, anySettingsDirty())
        .catch(function () {});
    }
  }

  function setAnswerDirty(value) {
    /* Only syncs to Python on an actual change, not on every
       keystroke -- answerDirty is set repeatedly as the student
       types, but only the false->true transition is new news. */
    if (value !== answerDirty) {
      answerDirty = value;
      syncDirtyState();
    }
  }

  function setPracticeModeSettingsDirty(value) {
    /* Same change-only guard as setModuleSettingsDirty, for the
       Settings modal's staged practice/proficiency mode toggle. */
    if (value !== practiceModeSettingsDirty) {
      practiceModeSettingsDirty = value;
      syncDirtyState();
    }
  }

  function setMasterySettingsDirty(value) {
    /* Same change-only guard as setModuleSettingsDirty, for the
       Settings modal's staged mastery-override/require-full-pools
       edits -- a separate flag so each section's own save button
       only clears its own staged edits, but both feed the same
       combined dirty state (see syncDirtyState). */
    if (value !== masterySettingsDirty) {
      masterySettingsDirty = value;
      syncDirtyState();
    }
  }

  function setMcRandomizeSettingsDirty(value) {
    /* Same change-only guard as setMasterySettingsDirty, for the
       Settings modal's staged mc-choice-randomization checkbox. */
    if (value !== mcRandomizeSettingsDirty) {
      mcRandomizeSettingsDirty = value;
      syncDirtyState();
    }
  }

  function setLearnMoreSettingsDirty(value) {
    /* Same change-only guard as setMasterySettingsDirty, for the
       Settings modal's staged learn-more-on-wrong/-right checkboxes. */
    if (value !== learnMoreSettingsDirty) {
      learnMoreSettingsDirty = value;
      syncDirtyState();
    }
  }

  function setCodeSettingsDirty(value) {
    /* Same change-only guard as setMasterySettingsDirty, for the
       Settings modal's staged per-concept code_handwritten edits. */
    if (value !== codeSettingsDirty) {
      codeSettingsDirty = value;
      syncDirtyState();
    }
  }

  function setMinSimilaritySettingsDirty(value) {
    /* Same change-only guard as setCodeSettingsDirty, for the
       Settings modal's staged minimum-handwritten-similarity field --
       a separate flag from codeSettingsDirty even though both live
       in the same "Code questions" section, since they save via
       different Api methods (save_handwritten_similarity_settings
       vs. save_code_handwritten_settings). */
    if (value !== minSimilaritySettingsDirty) {
      minSimilaritySettingsDirty = value;
      syncDirtyState();
    }
  }

  function setTypeMixSettingsDirty(value) {
    /* Same change-only guard as setCodeSettingsDirty, for the
       Settings modal's staged type_mix edits. */
    if (value !== typeMixSettingsDirty) {
      typeMixSettingsDirty = value;
      syncDirtyState();
    }
  }

  // ---- question rendering ----

  var emptyState = document.getElementById("emptyState");
  var questionBody = document.getElementById("questionBody");
  var qTitle = document.getElementById("qTitle");
  var qPrompt = document.getElementById("qPrompt");
  var textarea = document.getElementById("answerInput");
  var mcChoices = document.getElementById("mcChoices");
  var shortInput = document.getElementById("shortInput");
  var uploadBtn = document.getElementById("uploadHandwritten");
  var languageBadge = document.getElementById("languageBadge");
  var submitBtn = document.getElementById("submitAnswer");
  var feedbackResult = document.getElementById("feedbackResult");
  var feedbackIcon = document.getElementById("feedbackIcon");
  var feedbackVerdict = document.getElementById("feedbackVerdict");
  var feedbackDetail = document.getElementById("feedbackDetail");
  var feedbackSolution = document.getElementById("feedbackSolution");
  var feedbackSolutionCode = document.getElementById("feedbackSolutionCode");
  var feedbackLearnMore = document.getElementById("feedbackLearnMore");
  var nextBtn = document.getElementById("nextQuestion");

  var current = null; // the current question payload, or null
  var answerDirty = false; // true once the current answer has unsubmitted
  // content -- see refreshMain()'s discard-confirm for why this matters
  // now that goal/plan changes can replace the current question.

  function escapeHtml(s) {
    /* Escape the few characters that matter before injecting text as
       HTML -- question content isn't attacker-controlled, but this
       keeps a literal "<" in a prompt from being treated as a tag. */
    return s
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function renderPromptHtml(text) {
    /* A minimal Markdown subset: paragraphs split on a blank line
       (matching CommonMark, so a prose block can sit next to its own
       $$...$$ math block without the two running together), plus
       inline `code` spans and italic/bold emphasis, written the
       usual Markdown way with single or double asterisks (bold
       matched first -- see below). Within a paragraph, a lone
       newline is a
       CommonMark "soft break" -- the author's own hand-wrapping in
       the .md source, at whatever column that file happens to be
       wrapped at, not a real line break -- so it's collapsed to a
       space and left for the browser to reflow to the pane's actual
       width, instead of rendering the source's own wrapping as a
       forced break (which is what plain `white-space: pre-wrap`
       could not avoid, since CSS alone can't tell "one newline" from
       "two" any differently). $$/$ math itself is handled separately,
       after this, by KaTeX's auto-render.

       A *multi-line* fenced block (one left in the prompt body for a
       code-reading mc/short question, e.g. while_loops_basic4/
       while_loop_control3, or a plain syntax-highlighting example
       such as ```python/```java -- question.py only extracts
       starter/tests/solution/expected/stdin-tagged fences out of the
       prompt, so anything else, tagged or not, stays here) is pulled
       out and rendered as a <pre> block *before* the paragraph
       splitting above runs, since that splitting only breaks on
       blank lines and would otherwise collapse every internal
       newline inside the fence to a space along with genuine prose
       -- caught directly from a real screenshot, not assumed: a
       multi-line snippet rendered as one run-on, reflowed line. A
       second bug caught the same way, later: a *tagged* fence
       (```python) didn't match the original untagged-only pattern at
       all, so it fell through to the inline-span handling below
       instead -- flattening its newlines to spaces and rendering the
       tag word itself as visible text inside a one-line <code> span.
       The language tag (if any) is matched and discarded here -- not
       used for a `language-python`-style CSS hook, since nothing in
       `static/` does real syntax highlighting to hook into yet.
       Matched by the same backtick-run backreference as the inline
       case, but requiring a newline (an optional tag word allowed
       first) right after the opening run and right before the
       closing one, so a single-line ``` code ``` (all on one line)
       still falls through to the ordinary inline-span handling
       below, unaffected. Swapped out for a null-byte placeholder
       (never otherwise produced by escapeHtml) so the surrounding
       prose's own paragraph-split/flatten/escape pass leaves it
       alone, then substituted back in, already-escaped, at the end.

       The opening and closing backtick delimiters are a run of any
       length, matched by backreference (`` `` ``/``` ``` ``, not
       just `` ` ``), mirroring CommonMark's own rule for a run
       longer than one -- content still can't contain a backtick at
       all, since nothing here needs the longer-run-as-escape case
       CommonMark allows that for. Content authored with a double
       backtick around plain text (no backtick inside) is common
       enough a slip -- RST's own code-span syntax -- that it's
       cheaper to accept here than to keep finding and fixing by
       hand. */
    var blocks = [];
    var withoutFences = text.replace(
      /(`{3,})(\w*)\n([\s\S]*?)\n\1/g,
      function (_match, _fence, _tag, content) {
        blocks.push("<pre>" + escapeHtml(content) + "</pre>");
        return "\u0000BLOCK" + (blocks.length - 1) + "\u0000";
      }
    );

    var html = withoutFences
      .split(/\n\s*\n+/)
      .map(function (para) {
        var flat = para.replace(/\s*\n\s*/g, " ").trim();
        var escaped = escapeHtml(flat);

        /* Inline code spans are pulled out to a placeholder before
           emphasis runs, so a literal `*` inside a `code` span (e.g.
           `*args`) is never mistaken for emphasis markup. */
        var spans = [];
        var withoutSpans = escaped.replace(
          /(`+)([^`]+?)\1/g,
          function (_m, _tick, content) {
            spans.push("<code>" + content + "</code>");
            return "\u0002SPAN" + (spans.length - 1) + "\u0002";
          }
        );

        /* **bold** must be matched before *italic* -- a lazy
           single-asterisk pattern run first against "**bold**"
           backtracks past the first `*` and only consumes the inner
           `*bold*`, leaving two stray literal asterisks behind. */
        var emphasized = withoutSpans
          .replace(/\*\*([^*]+?)\*\*/g, "<strong>$1</strong>")
          .replace(/\*([^*]+?)\*/g, "<em>$1</em>");

        return emphasized.replace(
          /\u0002SPAN(\d+)\u0002/g,
          function (_m, i) {
            return spans[Number(i)];
          }
        );
      })
      .join("<br><br>");

    return html.replace(/\u0000BLOCK(\d+)\u0000/g, function (_m, i) {
      return blocks[Number(i)];
    });
  }

  function renderMath(el) {
    /* Render any $$...$$/$...$ math in el in place; a no-op until the
       deferred KaTeX scripts have loaded. */
    if (window.renderMathInElement) {
      renderMathInElement(el, {
        delimiters: [
          { left: "$$", right: "$$", display: true },
          { left: "$", right: "$", display: false },
        ],
      });
    }
  }

  function showEditor(type) {
    /* Show the one answer editor matching the current question's
       type; code/mc/short are rendered quite differently (an open
       text area vs. a fixed set of choices vs. a single line).
       code_handwritten reuses the same textarea as code -- it's just
       populated by an OCR upload instead of starter text. math_expr
       reuses the same single-line box as short -- the student can
       type either sympy or LaTeX syntax, so no dedicated widget. */
    textarea.hidden = type !== "code" && type !== "code_handwritten";
    mcChoices.hidden = type !== "mc";
    shortInput.hidden = type !== "short" && type !== "math_expr";
    uploadBtn.hidden = type !== "code_handwritten";
  }

  function updateMcSelectedStyles() {
    /* Highlight whichever mc option's radio is currently checked. */
    mcChoices.querySelectorAll(".mc-option").forEach(function (opt) {
      opt.classList.toggle("selected", opt.querySelector("input").checked);
    });
  }

  mcChoices.addEventListener("change", function (e) {
    /* Delegated: the mc options are rebuilt fresh on every question,
       so a single listener on the container outlives them. */
    if (e.target && e.target.name === "mcAnswer") {
      updateMcSelectedStyles();
      setAnswerDirty(true);
    }
  });

  textarea.addEventListener("input", function () {
    setAnswerDirty(true);
  });

  var CODE_INDENT = "    "; // 4 spaces, matching the bundled starter templates

  function indentSelectedLines(outdent) {
    /* Indent/outdent every line the current selection touches, like
       a real code editor -- used when Tab/Shift+Tab is pressed with
       more than just a bare cursor selected. */
    var value = textarea.value;
    var start = textarea.selectionStart;
    var end = textarea.selectionEnd;
    var lineStart = value.lastIndexOf("\n", start - 1) + 1;
    var lineEnd = value.indexOf("\n", end);
    if (lineEnd === -1) {
      lineEnd = value.length;
    }

    var startDelta = 0;
    var totalDelta = 0;
    var newLines = value
      .slice(lineStart, lineEnd)
      .split("\n")
      .map(function (line, i) {
        if (outdent) {
          var removed = 0;
          if (line.slice(0, CODE_INDENT.length) === CODE_INDENT) {
            removed = CODE_INDENT.length;
          } else if (line.charAt(0) === "\t") {
            removed = 1;
          }
          if (i === 0) {
            startDelta = -removed;
          }
          totalDelta -= removed;
          return line.slice(removed);
        }

        if (i === 0) {
          startDelta = CODE_INDENT.length;
        }
        totalDelta += CODE_INDENT.length;
        return CODE_INDENT + line;
      });

    textarea.value =
      value.slice(0, lineStart) + newLines.join("\n") + value.slice(lineEnd);
    textarea.selectionStart = Math.max(lineStart, start + startDelta);
    textarea.selectionEnd = end + totalDelta;
  }

  textarea.addEventListener("keydown", function (e) {
    /* Plain textareas treat Tab as "move focus to the next element,"
       which makes a code editor unusable for indentation -- Tab
       instead inserts CODE_INDENT at the cursor (or indents every
       selected line); Shift+Tab removes one level instead. Both
       languages' starter templates already use 4-space indentation,
       so spaces are inserted rather than a literal tab character,
       avoiding Python's tabs-vs-spaces TabError entirely. */
    if (e.key !== "Tab" || textarea.disabled) {
      return;
    }

    e.preventDefault();

    if (textarea.selectionStart === textarea.selectionEnd && !e.shiftKey) {
      var pos = textarea.selectionStart;
      textarea.value =
        textarea.value.slice(0, pos) +
        CODE_INDENT +
        textarea.value.slice(pos);
      textarea.selectionStart = textarea.selectionEnd =
        pos + CODE_INDENT.length;
    } else {
      indentSelectedLines(e.shiftKey);
    }

    setAnswerDirty(true);
  });
  shortInput.addEventListener("input", function () {
    setAnswerDirty(true);
  });

  function renderQuestion(q) {
    /* Render a question payload (or null, for "nothing to practice"
       right now) into the Question/Answer panes. */
    current = q;
    feedbackResult.hidden = true;
    nextBtn.hidden = true;
    setAnswerDirty(false); // a freshly-rendered question has no draft yet

    if (!q) {
      emptyState.hidden = false;
      questionBody.hidden = true;
      qTitle.hidden = true; // now a sticky-header sibling of
      // questionBody, not its child (see wiki/decisions/
      // plan-pane-concept-focus.md's sticky-headers Follow-on), so
      // it needs its own visibility toggle alongside questionBody's
      submitBtn.disabled = true;
      languageBadge.hidden = true;
      return;
    }

    emptyState.hidden = true;
    questionBody.hidden = false;
    qTitle.hidden = false;
    submitBtn.disabled = false;

    qTitle.textContent = q.title;
    qPrompt.innerHTML = renderPromptHtml(q.prompt);
    renderMath(qPrompt);

    /* Shown for every code/code_handwritten question, Python
       included, so the Answer pane always says what language is
       expected rather than only calling out the non-default one. */
    languageBadge.hidden = !(
      (q.type === "code" || q.type === "code_handwritten") && q.language
    );
    if (!languageBadge.hidden) {
      languageBadge.textContent =
        q.language.charAt(0).toUpperCase() + q.language.slice(1);
    }

    showEditor(q.type);
    if (q.type === "code") {
      textarea.disabled = false;
      textarea.placeholder = "";
      textarea.value = q.starter || "";
    } else if (q.type === "code_handwritten") {
      textarea.disabled = true;
      textarea.placeholder =
        "Upload a photo of your handwritten code to begin...";
      textarea.value = "";
      submitBtn.disabled = true; // re-enabled once an upload succeeds
    } else if (q.type === "mc") {
      mcChoices.innerHTML = (q.choices || [])
        .map(function (c) {
          return (
            '<label class="mc-option"><input type="radio" ' +
            'name="mcAnswer" value="' +
            c.letter +
            '"><span>' +
            c.text +
            "</span></label>"
          );
        })
        .join("");
    } else if (q.type === "short" || q.type === "math_expr") {
      shortInput.value = "";
    }
  }

  function collectResponse() {
    /* Read whatever the student entered in the active answer editor. */
    if (current.type === "code" || current.type === "code_handwritten") {
      return textarea.value;
    }
    if (current.type === "mc") {
      var picked = mcChoices.querySelector("input:checked");
      return picked ? picked.value : "";
    }
    if (current.type === "short" || current.type === "math_expr") {
      return shortInput.value;
    }
    return ""; // handwritten: submit() rejects this itself
  }

  uploadBtn.addEventListener("click", function () {
    /* Opens a native file dialog (Python side), OCRs the pick, and
       loads the result into the code editor -- the student edits it
       there before submitting, same as any code question. */
    if (!current) {
      return;
    }

    callApi("upload_code_handwritten", current.id)
      .then(function (text) {
        if (text === null) {
          return; // dialog was cancelled
        }
        textarea.value = text;
        textarea.disabled = false;
        submitBtn.disabled = false;
        setAnswerDirty(true); // unsubmitted content now sits in the editor
      })
      .catch(function () {}); // already shown via callApi's banner
  });

  // ---- plan tree (concept drill-down + question selection) ----

  var planList = document.getElementById("planList");
  var jumpToCurrentQuestionBtn = document.getElementById(
    "jumpToCurrentQuestionBtn"
  );
  var planConceptFocusInput = document.getElementById(
    "planConceptFocusInput"
  );
  var planConceptFocusList = document.getElementById(
    "planConceptFocusList"
  );
  var planConceptFocusBtn = document.getElementById("planConceptFocusBtn");
  var planConceptFocusError = document.getElementById(
    "planConceptFocusError"
  );
  var MARK_CLASS = { "✓": "done", "?": "pending" };
  var planConceptNames = []; // this render's own concept names, sorted --
  // what renderConceptSuggestions() filters against; see
  // populatePlanConceptFocusList()
  var conceptSuggestionActiveIndex = -1; // which suggestion (if any)
  // Up/Down arrow navigation has highlighted, as an index into
  // planConceptFocusList's own children -- -1 means none; see
  // setActiveSuggestion()
  var planTreeExpanded = false; // sticky "Expand all"/"Collapse all" state
  var planTreeInverted = false; // sticky "Foundation view"/"Goal view" state
  var manuallyExpandedConcepts = new Set(); // sticky per-concept expand state,
  // keyed by name (not DOM identity) so it survives renderPlanTree's full
  // rebuild on every refresh, including a tree-direction change -- see
  // wiki/decisions/plan-pane-concept-focus.md's "Follow-on" section.

  function conceptMarkStyle(done, total) {
    /* An inline conic-gradient fill proportional to done/total, on
       the same .tree-mark circle every concept node uses -- a real
       CSS circle, not a Unicode/emoji glyph, since those render at
       different optical weights/sizes even at the same declared
       font-size (see wiki/decisions/gui-practice-screen-layout.md).
       Green (--success), distinct from a question's own star mark
       below -- shape alone (circle vs. star) already separates
       concept progress from question mastery, so reusing the same
       color family for both isn't ambiguous. */
    var frac = total > 0 ? done / total : 0;
    var deg = Math.round(frac * 360);
    return (
      "background: conic-gradient(var(--success) " +
      deg +
      "deg, var(--border) " +
      deg +
      "deg);"
    );
  }

  /* A five-point star outline, shared by every question mark below --
     filled solid for "mastered," outline-only (optionally dashed for
     "pending review") otherwise. One shared polygon, styled per state
     via CSS classes on the row, mirroring how conceptMarkStyle's one
     circle is reused for every concept regardless of its own state. */
  var STAR_POLYGON =
    "12 2, 15.09 8.26, 22 9.27, 17 14.14, 18.18 21.02, " +
    "12 17.77, 5.82 21.02, 7 14.14, 2 9.27, 8.91 8.26";

  function renderQuestionRow(q) {
    /* One leaf row under a concept node -- current, mastered/pending,
       and selectable (clickable) vs. locked (greyed out, inert) are
       all shown, matching the mockup's "shown but greyed out, not
       hidden" rule for a not-yet-reached question. */
    var classes = "tree-row tree-question-row " + (MARK_CLASS[q.mark] || "");
    if (q.current) {
      classes += " current";
    }
    if (!q.selectable) {
      classes += " locked";
    }

    /* A "roving tabindex": only the current row (if selectable) is a
       real Tab stop -- every other selectable row is still
       focusable via .focus() (for arrow-key stepping, see the
       planList keydown handler below) but skipped by Tab itself.
       With plans running to thousands of questions (see
       pblearn_extra_mods' own practice modules), giving every row
       tabindex="0" would make a single Tab press from elsewhere in
       the GUI land on the first of potentially hundreds of rows
       instead of skipping the tree entirely -- this is the same
       trick a <select>/listbox widget uses. A locked row gets no
       tabindex at all, matching its own pointer-events: none. */
    var tabindexAttr = "";
    if (q.selectable) {
      tabindexAttr = q.current ? ' tabindex="0"' : ' tabindex="-1"';
    }

    return (
      '<div class="' +
      classes +
      '" data-qid="' +
      escapeHtml(q.id) +
      '"' +
      tabindexAttr +
      '><svg class="tree-star" viewBox="0 0 24 24" aria-hidden="true">' +
      '<polygon points="' +
      STAR_POLYGON +
      '"></polygon></svg><span class="tree-title">' +
      escapeHtml(q.title) +
      "</span></div>"
    );
  }

  function renderConceptNode(node) {
    /* Recursively render one concept node (or a lightweight
       "already shown above" marker for a repeat via a
       diamond-shaped dependency). Returns {html, names} so the full
       set of real (non-duplicate) concept names in this subtree can
       be collected in the same walk, for the "jump to concept"
       picker's options (see focusConcept()/populatePlanConceptFocusList()
       below). A node starts expanded only if the user manually
       opened it (manuallyExpandedConcepts) -- it does *not*
       auto-expand toward the current question any more; see
       focusCurrentQuestion() for the explicit, one-click way to find
       it instead (wiki/architecture/gui.md's "Follow-on" on this).

       A node also force-opens if a *descendant* is manually
       expanded (tracked bottom-up into the returned "expanded"
       field, same mechanism the old containsCurrent used), not just
       when its own name is in the set -- otherwise, switching
       "Start at top"/"End at top" rebuilds a genuinely different
       tree shape with different ancestors, and an expanded concept
       several levels down would be individually still "expanded"
       but practically invisible, hidden behind newly-collapsed
       ancestors that were never themselves clicked open in the new
       shape. See wiki/architecture/gui.md's "Follow-on" for the
       reported symptom this fixes. A duplicate stub never
       propagates this -- it isn't really this concept's rendered
       position, so it says nothing about whether its *real*
       occurrence (elsewhere, with its own real ancestor chain)
       needs opening.

       Its own .tree-concept-row gets tabindex="-1" unconditionally
       (concepts are never "locked" the way a question can be) --
       requested directly, so Up/Down arrow-key stepping (see the
       keydown handler below) can rest on a concept as an inert stop,
       not just step through questions. A duplicate stub gets none:
       it has no .tree-concept-row of its own to make focusable in
       the first place. */
    if (node.duplicate) {
      return {
        html:
          '<div class="tree-row tree-dup" data-concept="' +
          escapeHtml(node.name) +
          '" title="Click to jump to where this is shown">' +
          '<span class="tree-title">' +
          escapeHtml(node.name) +
          " <em>(shown above)</em></span></div>",
        names: [],
        expanded: false,
      };
    }

    var childParts = node.children.map(renderConceptNode);
    var names = [node.name];
    var manuallyExpanded = manuallyExpandedConcepts.has(node.name);
    childParts.forEach(function (part) {
      names = names.concat(part.names);
      manuallyExpanded = manuallyExpanded || part.expanded;
    });

    var bodyHtml =
      node.questions.map(renderQuestionRow).join("") +
      childParts
        .map(function (part) {
          return part.html;
        })
        .join("");

    /* A concept's [done/total] count doubles as a button opening a
       tiny inline control to set how many of its questions to
       require -- only concepts get_plan_tree() flags "poolable"
       (more than one question teaches it, whether or not it's
       already sized that way) get one; a concept with just one
       question has nothing to pick among. total only counts
       questions currently chosen into the plan, which can be fewer
       than what's actually available (a default "2 of output" pool
       when 3 providers exist, say) -- max_providers is the real
       ceiling a single-concept edit could be raised to ("and
       prerequisites" instead caps each prerequisite at its own
       ceiling server-side, since they can differ). */
    var countHtml = node.poolable
      ? '<button class="tree-count tree-count-edit" data-concept="' +
        escapeHtml(node.name) +
        '" title="Set pool size (up to ' +
        node.max_providers +
        ')">[' +
        node.done +
        "/" +
        node.total +
        "]</button>"
      : '<span class="tree-count">[' +
        node.done +
        "/" +
        node.total +
        "]</span>";

    var poolEditHtml = node.poolable
      ? '<div class="pool-edit" hidden data-concept="' +
        escapeHtml(node.name) +
        '" data-max="' +
        node.max_providers +
        '"><input type="number" min="1" max="' +
        node.max_providers +
        '" class="pool-edit-n" value="' +
        node.total +
        '"><span class="pool-edit-max">of ' +
        node.max_providers +
        " available</span>" +
        '<label><input type="checkbox" class="pool-edit-recursive"> ' +
        "and prerequisites</label>" +
        '<button class="btn pool-edit-save">Set</button>' +
        '<button class="icon-btn pool-edit-cancel">&#10005;</button>' +
        '<p class="modal-error pool-edit-error" hidden></p></div>'
      : "";

    return {
      html:
        '<div class="tree-node' +
        (manuallyExpanded ? " expanded" : "") +
        '" data-concept="' +
        escapeHtml(node.name) +
        '"><div class="tree-row tree-concept-row" tabindex="-1">' +
        '<button class="tree-toggle" aria-label="Toggle">&#9656;</button>' +
        '<span class="tree-mark" style="' +
        conceptMarkStyle(node.done, node.total) +
        '"></span><span class="tree-title">' +
        escapeHtml(node.name) +
        "</span>" +
        countHtml +
        "</div>" +
        poolEditHtml +
        '<div class="tree-children">' +
        bodyHtml +
        "</div></div>",
      names: names,
      expanded: manuallyExpanded,
    };
  }

  function populatePlanConceptFocusList(names) {
    /* Stores this render's own concept names for
       renderConceptSuggestions() to filter against, so suggestions
       only ever offer concepts actually in the current plan --
       anything else couldn't be found anyway, and this needs no
       separate bridge call to enumerate concepts. Also hides any
       suggestions panel left open from before this refresh, which
       would otherwise show names from the *previous* plan for a
       moment before the next keystroke corrected it. */
    planConceptNames = names.slice().sort();
    hideConceptSuggestions();
  }

  function hideConceptSuggestions() {
    planConceptFocusList.hidden = true;
    planConceptFocusList.innerHTML = "";
    conceptSuggestionActiveIndex = -1;
  }

  function renderConceptSuggestions() {
    /* pblearn's own suggestions dropdown, replacing a native <input
       list>/<datalist> pairing that used to live here (removed --
       see wiki/decisions/plan-pane-concept-focus.md's Follow-on for
       why: a real user found a leftover native dropdown-indicator
       triangle, and hiding just that indicator via CSS didn't work
       against the real PyQt6-WebEngine build pblearn actually runs
       in). Matches by substring, not just prefix -- the same
       forgiving match a user typing part of a concept name would
       expect -- and shows every concept when the box is empty,
       mirroring a native datalist's own click-with-nothing-typed
       behavior. Up/Down arrow-key highlighting is reimplemented from
       scratch here (setActiveSuggestion()), since dropping the native
       <datalist> dropped that browser-handled behavior along with it
       -- requested directly, a real gap the first version of this
       dropdown left open. Always rebuilt fresh on every keystroke, so
       any previous highlight is stale by construction -- reset here
       rather than trying to preserve it across a changed match set. */
    conceptSuggestionActiveIndex = -1;

    var query = planConceptFocusInput.value.trim().toLowerCase();
    var matches = query
      ? planConceptNames.filter(function (name) {
          return name.toLowerCase().indexOf(query) !== -1;
        })
      : planConceptNames;

    if (!matches.length) {
      hideConceptSuggestions();
      return;
    }

    planConceptFocusList.innerHTML = matches
      .map(function (name) {
        return (
          '<div class="concept-suggestion" role="option" data-name="' +
          escapeHtml(name) +
          '">' +
          escapeHtml(name) +
          "</div>"
        );
      })
      .join("");
    planConceptFocusList.hidden = false;
  }

  function setActiveSuggestion(index) {
    /* Moves the Up/Down arrow-key highlight to index (clamped to the
       suggestion list's own bounds), previews that suggestion's name
       in the input (matching a native datalist's own arrow-key
       preview behavior), and scrolls it into view *within the
       suggestions panel itself* -- deliberately not
       Element.scrollIntoView(), which would walk every scrolling
       ancestor including the Plan pane itself; this only ever needs
       to adjust the panel's own scrollTop, never the pane's. Setting
       .value here is a plain property assignment, not real typing, so
       it does not fire its own "input" event and re-trigger
       renderConceptSuggestions() (confirmed directly) -- the
       highlight this call just set would otherwise immediately reset
       itself. */
    var items = planConceptFocusList.children;
    if (!items.length) {
      return;
    }

    index = Math.max(0, Math.min(index, items.length - 1));
    if (conceptSuggestionActiveIndex >= 0) {
      items[conceptSuggestionActiveIndex].classList.remove("active");
    }

    conceptSuggestionActiveIndex = index;
    var item = items[index];
    item.classList.add("active");

    if (item.offsetTop < planConceptFocusList.scrollTop) {
      planConceptFocusList.scrollTop = item.offsetTop;
    } else if (
      item.offsetTop + item.offsetHeight >
      planConceptFocusList.scrollTop + planConceptFocusList.clientHeight
    ) {
      planConceptFocusList.scrollTop =
        item.offsetTop + item.offsetHeight - planConceptFocusList.clientHeight;
    }

    planConceptFocusInput.value = item.dataset.name;
  }

  function renderPlanTree(tree) {
    /* Render get_plan_tree()'s nested payload. Every node starts
       collapsed (except one the user has manually opened before --
       see manuallyExpandedConcepts) unless the sticky Expand-all
       state forces everything open; there's no more auto-expand
       toward the current question -- see focusCurrentQuestion()
       for the explicit replacement. */
    if (!tree.roots.length) {
      planList.innerHTML = '<p class="plan-empty">No goals set.</p>';
      populatePlanConceptFocusList([]);
      jumpToCurrentQuestionBtn.disabled = true;
      return;
    }

    var rootParts = tree.roots.map(renderConceptNode);
    planList.innerHTML = rootParts
      .map(function (part) {
        return part.html;
      })
      .join("");

    var names = [];
    rootParts.forEach(function (part) {
      names = names.concat(part.names);
    });
    populatePlanConceptFocusList(names);

    if (planTreeExpanded) {
      planList.querySelectorAll(".tree-node").forEach(function (n) {
        n.classList.add("expanded");
      });
    }

    jumpToCurrentQuestionBtn.disabled = !planList.querySelector(
      ".tree-question-row.current"
    );
  }

  function refreshPlan() {
    /* Re-fetch and redraw the plan tree, anchored to whichever
       question is actually on screen right now, not
       next_question()'s own recommendation -- those can differ once
       a different, still-selectable question has been clicked
       directly, since that doesn't record an attempt and so doesn't
       move the backend's own pick. Falls back to it (current is
       null) before anything has been loaded yet. */
    return callApi(
      "get_plan_tree",
      current ? current.id : null,
      planTreeInverted
    ).then(renderPlanTree);
  }

  function markExpanded(node) {
    /* Expands node and records it in manuallyExpandedConcepts,
       exactly like a manual toggle click -- shared by the toggle
       click handler and revealTreeNode() below, so a reveal
       survives the next refresh (e.g. picking a different question
       to work on, which calls refreshPlan() just like a direction
       toggle does) instead of silently collapsing back. Reported
       directly: a reveal used to be a one-shot, DOM-only expand with
       no persistence, which looked fine until the very next render
       quietly undid it. */
    node.classList.add("expanded");
    if (node.dataset.concept) {
      manuallyExpandedConcepts.add(node.dataset.concept);
    }
  }

  function moveSelectionCursor(row) {
    /* Moves the roving tabindex -- the one row, question or concept,
       that's the real keyboard focus target right now -- onto row,
       and gives it real focus. Shared by every "move the keyboard
       cursor here" action: Up/Down arrow-key stepping (onto a
       question, via stepToQuestion(), and onto an inert concept
       stop, via moveInertFocus()), and "Jump to current
       question"/"Jump to concept" (both via revealTreeNode() below).
       Only moves tabindex/focus -- scrolling and any one-off visual
       flash stay each caller's own job, since they genuinely differ
       (arrow-key stepping wants an instant, un-animated scroll; a
       Jump wants revealTreeNode()'s own existing smooth scroll and
       flash). A plain [tabindex="0"] lookup, not scoped to
       ".tree-question-row.current", since the cursor can now rest on
       a concept row too, which never carries .current at all.

       Also toggles "kbd-cursor" -- a plain class, not a reliance on
       :focus/:focus-visible -- since a real macOS report (confirmed
       directly by extracting and diffing the shipped build's own
       bundled style.css, ruling out a packaging gap) showed the ring
       still didn't appear there even after an earlier fix flipped
       :focus-visible's own fallback direction. That fix only helps
       if :focus-visible is *unsupported*; it does nothing if WebKit
       instead supports it but simply never considers a scripted
       row.focus() call (made from inside this exact keydown-handler
       call stack) "visible" focus to begin with, unlike Chromium,
       which does -- a real, reported cross-engine heuristic gap, not
       a fallback-direction bug. A plain class sidesteps the
       heuristic entirely: it's set here, by us, only when the
       keyboard cursor is deliberately moved, never by any native
       click-to-focus behavior a row might also pick up for free. */
    var previous = planList.querySelector('[tabindex="0"]');
    if (previous && previous !== row) {
      previous.setAttribute("tabindex", "-1");
      previous.classList.remove("kbd-cursor");
    }
    row.setAttribute("tabindex", "0");
    row.classList.add("kbd-cursor");
    row.focus();
  }

  function revealTreeNode(target, flashRow) {
    /* Shared by focusConcept() and focusCurrentQuestion(): expands
       target plus every ancestor up to the tree's root, so it's
       actually reachable/visible rather than hidden behind a
       collapsed parent, moves real keyboard focus onto flashRow (not
       just a scroll/highlight -- confirmed directly that a native
       click on either button doesn't reliably leave focus there on
       its own: WebKit doesn't move focus to a clicked <button> at
       all, so the row keeps whatever focus it already happened to
       have, while Chromium/QtWebEngine *does* move focus to the
       button itself, leaving the row with none), then scrolls
       flashRow into view and briefly highlights it. */
    markExpanded(target);
    var ancestor = target.parentElement;
    while (ancestor && ancestor !== planList) {
      if (ancestor.classList && ancestor.classList.contains("tree-node")) {
        markExpanded(ancestor);
      }
      ancestor = ancestor.parentElement;
    }

    moveSelectionCursor(flashRow);
    flashRow.scrollIntoView({ behavior: "smooth", block: "start" });
    flashRow.classList.add("tree-node-focus-flash");
    setTimeout(function () {
      flashRow.classList.remove("tree-node-focus-flash");
    }, 1500);
  }

  function revealAncestors(row) {
    /* Expands every *ancestor* .tree-node above row's own innermost
       one -- the same ancestor-walk revealTreeNode() does for a
       concept jump, factored out and used by Up/Down arrow-key
       stepping instead, deliberately with no flash/smooth-scroll
       here -- stepping should stay snappy even when it's also
       revealing a new branch, not play an animation on every single
       keypress.

       A question row's own immediate parent is .tree-children (never
       itself a .tree-node), so starting the walk from row.parentElement
       already only ever visits genuine ancestors, same as before. A
       concept row's own immediate parent *is* its own .tree-node,
       though (it's the first thing inside one, see
       renderConceptNode()) -- stepping onto a still-collapsed concept
       should reveal it, not also force its own children open the way
       a manual toggle or a deliberate "Jump to concept" would, so the
       walk starts one level higher for a concept row specifically,
       skipping its own node on purpose. */
    var startFrom = row.classList.contains("tree-concept-row")
      ? row.closest(".tree-node").parentElement
      : row.parentElement;

    var ancestor = startFrom;
    while (ancestor && ancestor !== planList) {
      if (ancestor.classList && ancestor.classList.contains("tree-node")) {
        markExpanded(ancestor);
      }
      ancestor = ancestor.parentElement;
    }
  }

  function focusConcept(name) {
    /* "Jump to concept": fires once per click/Enter, but the
       expand it produces is *not* one-shot -- revealTreeNode()
       records every node it opens in manuallyExpandedConcepts, the
       same as a manual toggle click, so it survives the next
       refreshPlan() (e.g. picking a different question to work on)
       instead of silently collapsing back. Only the scroll/flash
       are one-time. Looks the name up against the tree already
       rendered in the live DOM, via the same data-concept attribute
       convention renderConceptNode's pool-edit controls already use
       (concept names here are simple slugs, so CSS.escape is enough
       -- no further escaping concerns beyond what escapeHtml already
       handles when the attribute is written). */
    var trimmed = name.trim();
    if (!trimmed) {
      return;
    }

    var target = planList.querySelector(
      '.tree-node[data-concept="' + CSS.escape(trimmed) + '"]'
    );
    if (!target) {
      planConceptFocusError.textContent =
        "No such concept in the current plan.";
      planConceptFocusError.hidden = false;
      return;
    }

    planConceptFocusError.hidden = true;

    /* The node's own row is always the first .tree-concept-row in
       document order within it -- it comes before any nested child
       nodes' rows -- so a plain querySelector (first match) finds
       it without needing a child/descendant-scoped selector. */
    revealTreeNode(target, target.querySelector(".tree-concept-row"));
  }

  function focusCurrentQuestion() {
    /* "Jump to current question": like focusConcept(), but anchored
       on whichever question row is flagged .current rather than a
       typed-in concept name -- the explicit, one-click way back to
       "where am I" now that the tree no longer auto-expands there
       by default (see renderConceptNode()). Its reveal persists
       across the next refresh exactly like focusConcept()'s does
       (see revealTreeNode()'s own comment) -- picking a different
       question to practice next shouldn't collapse what was just
       opened. A no-op if there's nothing current to jump to --
       shouldn't normally fire, since the button is disabled in that
       case (see renderPlanTree()). */
    var row = planList.querySelector(".tree-question-row.current");
    if (!row) {
      return;
    }

    revealTreeNode(row.closest(".tree-node"), row);
  }

  jumpToCurrentQuestionBtn.addEventListener("click", focusCurrentQuestion);

  planConceptFocusBtn.addEventListener("click", function () {
    focusConcept(planConceptFocusInput.value);
  });

  planConceptFocusInput.addEventListener("keydown", function (e) {
    if (e.key === "Enter") {
      /* No special-casing for an arrow-key highlight here --
         setActiveSuggestion() already wrote that suggestion's name
         into the input itself, so this already jumps to whichever
         concept is currently shown, highlighted or just typed. */
      focusConcept(planConceptFocusInput.value);
      hideConceptSuggestions();
    } else if (e.key === "Escape") {
      hideConceptSuggestions();
    } else if (e.key === "ArrowDown" && !planConceptFocusList.hidden) {
      e.preventDefault();
      setActiveSuggestion(conceptSuggestionActiveIndex + 1);
    } else if (e.key === "ArrowUp" && !planConceptFocusList.hidden) {
      e.preventDefault();
      setActiveSuggestion(conceptSuggestionActiveIndex - 1);
    }
  });

  planConceptFocusInput.addEventListener("input", function () {
    planConceptFocusError.hidden = true;
    renderConceptSuggestions();
  });

  planConceptFocusInput.addEventListener("focus", renderConceptSuggestions);

  planConceptFocusInput.addEventListener("blur", hideConceptSuggestions);

  planConceptFocusList.addEventListener("mousedown", function (e) {
    /* mousedown, not click: fires before the input's own blur, so
       picking a suggestion doesn't hide this panel out from under
       the click before it lands. Jumps immediately on its own --
       requested directly: clicking a suggestion used to only fill
       the input, leaving Enter or the magnifying glass as a required
       separate second step. planConceptFocusError.hidden isn't set
       here directly any more -- focusConcept() already does that
       itself on both its success and failure paths. */
    var item = e.target.closest(".concept-suggestion");
    if (!item) {
      return;
    }

    e.preventDefault();
    planConceptFocusInput.value = item.dataset.name;
    hideConceptSuggestions();
    focusConcept(item.dataset.name);
  });

  planList.addEventListener("click", function (e) {
    var toggleBtn = e.target.closest(".tree-toggle");
    if (toggleBtn) {
      var toggledNode = toggleBtn.closest(".tree-node");
      var nowExpanded = toggledNode.classList.toggle("expanded");
      var toggledName = toggledNode.dataset.concept;
      if (toggledName) {
        if (nowExpanded) {
          manuallyExpandedConcepts.add(toggledName);
        } else {
          manuallyExpandedConcepts.delete(toggledName);
        }
      }
      return;
    }

    var dupRow = e.target.closest(".tree-dup");
    if (dupRow) {
      /* "(shown above)" on its own doesn't say *where* -- with the
         tree starting fully collapsed (see renderPlanTree()), the
         real occurrence can be several levels deep under an
         unrelated-looking branch, with nothing nearby to click.
         Reused focusConcept() (same jump a typed-in name triggers)
         rather than a second implementation, since the real
         occurrence is guaranteed to exist somewhere in the live DOM
         (get_plan_tree()'s own duplicate-marking can't produce an
         orphan -- see wiki/architecture/gui.md's "Follow-on"). */
      focusConcept(dupRow.dataset.concept);
      return;
    }

    var countBtn = e.target.closest(".tree-count-edit");
    if (countBtn) {
      var editRow = countBtn
        .closest(".tree-concept-row")
        .nextElementSibling;
      editRow.hidden = !editRow.hidden;
      return;
    }

    var cancelBtn = e.target.closest(".pool-edit-cancel");
    if (cancelBtn) {
      cancelBtn.closest(".pool-edit").hidden = true;
      return;
    }

    var saveBtn = e.target.closest(".pool-edit-save");
    if (saveBtn) {
      var editDiv = saveBtn.closest(".pool-edit");
      var concept = editDiv.dataset.concept;
      var n = parseInt(
        editDiv.querySelector(".pool-edit-n").value,
        10
      );
      var recursive = editDiv.querySelector(".pool-edit-recursive")
        .checked;
      var max = parseInt(editDiv.dataset.max, 10);
      var errorEl = editDiv.querySelector(".pool-edit-error");

      if (!n || n < 1) {
        errorEl.textContent = "Enter a whole number of 1 or more.";
        errorEl.hidden = false;
        return;
      }

      /* max is this one concept's own ceiling -- only meaningful as
         a client-side check for the non-recursive case. A recursive
         sweep can touch other concepts with different ceilings of
         their own, so that's left to the server's own validation,
         whose error names the specific concept and limit that
         actually failed. */
      if (!recursive && n > max) {
        errorEl.textContent =
          "Only " + max + " available for this concept.";
        errorEl.hidden = false;
        return;
      }

      callApi("set_pool_goal", concept, n, recursive).then(function (
        result
      ) {
        if (result.ok) {
          errorEl.hidden = true;
          editDiv.hidden = true;
          /* A pool-size change is a goal-list change like any other
             -- it can change which question next_question() would
             now pick, so the Question pane needs the same re-sync
             goal add/remove already gets, not just the tree
             (refreshPlan() alone left the Question pane showing a
             question that had quietly stopped being part of the
             plan at all). */
          refreshMain();
        } else {
          errorEl.textContent = result.error;
          errorEl.hidden = false;
        }
      });
      return;
    }

    var qRow = e.target.closest(".tree-question-row");
    if (qRow && !qRow.classList.contains("locked")) {
      goToQuestionAndFocus(qRow.dataset.qid);
    }
  });

  planList.addEventListener("keydown", function (e) {
    /* Up/Down arrow-key stepping between rows in the Plan tree,
       requested directly -- mirrors planConceptFocusInput's own
       existing Up/Down handling above, but stepping through the
       tree's actual rows instead of a suggestions dropdown. Scoped
       to a keydown *on* a tree-question-row or tree-concept-row
       (via the roving tabindex renderQuestionRow()/renderConceptNode()
       both set up) rather than listening globally, so this never
       steals Up/Down from the code editor, the Concept search box,
       or anywhere else arrow keys already mean something else. */
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") {
      return;
    }

    var activeRow = document.activeElement.closest(
      ".tree-question-row, .tree-concept-row"
    );
    if (!activeRow || !planList.contains(activeRow)) {
      return;
    }

    /* Every unlocked question row *and* every concept row, in
       document order, not just currently *visible* ones -- requested
       directly: stepping past the last visible row of an expanded
       concept should reveal and step into the next one, collapsed or
       not, the same way the tree's own rendering order already reads
       goal-end to foundation (or the reverse, inverted). Concept rows
       are included as inert stops (see moveInertFocus() below) for
       two real cases: every concept collapsed, where no question row
       is reachable at all until something is expanded, and a concept
       whose own questions are all locked (no permission yet), which
       previously had stepping skip straight past it with nothing to
       show it had even been reached. A .tree-dup stub never renders
       its own .tree-question-row/.tree-concept-row elements at all,
       so this never risks landing on a duplicate's own copy -- there
       isn't one. :not(.locked) on questions is the same "permitted to
       move there" gate a click already enforces (see the click
       handler above and .tree-question-row.locked's own
       pointer-events: none) -- concepts have no such gate, since
       they're never "locked" the way a question can be. */
    var rows = planList.querySelectorAll(
      ".tree-concept-row, .tree-question-row:not(.locked)"
    );
    var index = Array.prototype.indexOf.call(rows, activeRow);
    if (index === -1) {
      return;
    }

    var nextIndex = index + (e.key === "ArrowDown" ? 1 : -1);
    if (nextIndex < 0 || nextIndex >= rows.length) {
      return;
    }

    e.preventDefault();
    var targetRow = rows[nextIndex];
    revealAncestors(targetRow);
    if (targetRow.classList.contains("tree-question-row")) {
      stepToQuestion(targetRow);
    } else {
      moveInertFocus(targetRow);
    }
  });

  document
    .getElementById("expandAllPlan")
    .addEventListener("click", function () {
      planTreeExpanded = !planTreeExpanded;
      // Icon-only now (see wiki/decisions/plan-pane-concept-focus.md's
      // button-layout Follow-on) -- the tooltip carries what
      // textContent used to show directly. One static icon (a
      // diverging-chevron "unfold" glyph) covers both states, rather
      // than swapping between two -- see that same page's own
      // Follow-on on choosing it, so there's no icon-swap to do here
      // any more, just the tooltip.
      this.title = planTreeExpanded ? "Collapse all" : "Expand all";
      if (!planTreeExpanded) {
        // A genuine full reset -- otherwise a previously manually-
        // expanded concept would silently reopen on the next
        // unrelated refresh despite "Collapse all" having just run.
        manuallyExpandedConcepts.clear();
      }
      planList.querySelectorAll(".tree-node").forEach(function (n) {
        n.classList.toggle("expanded", planTreeExpanded);
      });
    });

  document
    .getElementById("treeDirection")
    .addEventListener("click", function () {
      /* Flips the Plan pane between goal-rooted ("End at top", the
         default) and foundation-rooted ("Start at top",
         get_plan_tree(inverted=True)) -- same node shape either
         way, so just a re-fetch + re-render, no renderer changes
         needed. A plain icon-btn toggle now, not a <select> (see
         wiki/decisions/plan-pane-concept-focus.md's button-layout
         Follow-on) -- planTreeInverted is the only source of truth
         for which end is on top; the "inverted" class/tooltip here
         are just that state's own visual mirror, not read back from
         anywhere. */
      planTreeInverted = !planTreeInverted;
      this.classList.toggle("inverted", planTreeInverted);
      this.title = planTreeInverted
        ? "Start at top (click to flip)"
        : "End at top (click to flip)";
      refreshPlan();
    });

  // ---- the practice loop itself ----

  function loadQuestion() {
    /* Fetch and render the current question. */
    return callApi("get_current").then(renderQuestion);
  }

  function goToQuestion(qid, options) {
    /* Switch the Question/Answer panes to a specific question (a
       Plan-tree click), or, with qid falsy, to next_question()'s own
       pick ("Next question") -- one place for the switch logic and
       its unsubmitted-draft guard, regardless of entry point, same
       as refreshMain() already does for goal/plan changes. No
       trailing .catch here, matching refreshMain()'s own convention:
       callApi() has already shown any failure via the error banner.

       options.skipPlanRefresh skips the trailing refreshPlan() --
       used by Up/Down arrow-key stepping (see stepToQuestion()
       below), where the Plan tree's own structure hasn't changed at
       all (only navigating, not submitting anything that could
       affect mastery/unlocking), so re-fetching and rebuilding the
       *entire* tree on every single keypress is pure waste: measured
       directly at ~0.2s and a ~450KB payload for a real 2700-question
       clone, which is exactly the "half a second to a second per
       keypress" a real user reported. A plain click still always
       refreshes -- clicking is infrequent enough that the cost
       doesn't matter, and it's the one existing, already-trusted
       behavior this deliberately leaves unchanged. */
    options = options || {};

    function proceed() {
      var fetchQuestion = qid
        ? callApi("get_question", qid).then(renderQuestion)
        : loadQuestion();

      if (options.skipPlanRefresh) {
        return fetchQuestion;
      }
      return fetchQuestion.then(refreshPlan);
    }

    if (answerDirty) {
      showConfirm(
        "You have an unsubmitted answer. Continue and discard it?",
        proceed
      );
      return;
    }

    return proceed();
  }

  function stepToQuestion(targetRow) {
    /* Up/Down arrow-key stepping's own switch: fetches and renders
       the new question (and still honors the unsubmitted-answer
       guard, via goToQuestion()) but updates which row is "current"
       directly in the existing DOM -- no refreshPlan() round trip,
       see goToQuestion()'s own docstring for why. Deliberately only
       moves "current"/the roving tabindex once the fetch has
       actually resolved (inside .then()), not eagerly on keydown --
       an unsubmitted-answer confirm could still cancel the whole
       switch, and this must not visually commit to a row the student
       might not actually move to.

       ".current" and the tabindex cursor are looked up/moved
       separately now, not as one single thing: the cursor can rest
       on an inert concept row (see moveInertFocus() below) with
       nothing ".current" at all, so whichever question was
       previously ".current" has to be found on its own -- a plain
       [tabindex="0"] lookup (what moveSelectionCursor() already does
       internally) would miss it entirely were the cursor currently
       on a concept. */
    var qid = targetRow.dataset.qid;
    var result = goToQuestion(qid, { skipPlanRefresh: true });
    if (!result || typeof result.then !== "function") {
      return result;
    }

    return result.then(function () {
      var previousCurrent = planList.querySelector(
        ".tree-question-row.current"
      );
      if (previousCurrent) {
        previousCurrent.classList.remove("current");
      }
      targetRow.classList.add("current");
      moveSelectionCursor(targetRow);
      targetRow.scrollIntoView({ block: "nearest" });
    });
  }

  function moveInertFocus(row) {
    /* Up/Down arrow-key stepping onto a concept row -- requested
       directly, for two real cases: every concept collapsed (a
       question row stays reachable by keyboard only while its own
       ancestor chain is expanded, so a fully-collapsed tree leaves
       nothing question-shaped to land on at all), and a concept
       whose own questions are *all* locked (proficiency mode, no
       permission yet) -- stepping used to skip straight past such a
       concept entirely, with nothing to show that it had even been
       reached. An inert stop: no question to fetch, nothing
       ".current" to move, just the keyboard cursor itself. */
    moveSelectionCursor(row);
    row.scrollIntoView({ block: "nearest" });
  }

  function goToQuestionAndFocus(qid) {
    /* goToQuestion(), then restores real keyboard focus onto qid's
       own row once refreshPlan()'s full tree rebuild (renderPlanTree()
       replaces planList's entire innerHTML) has landed -- a plain
       .focus() right before that rebuild would just be destroyed
       along with the old DOM node it was called on. Needed so Up/Down
       arrow-key stepping keeps working on the *next* keypress too,
       not just the first one, and so a plain mouse click on a row
       also leaves it keyboard-navigable from immediately afterward,
       without requiring a separate Tab first.

       goToQuestion() doesn't always return a promise -- with an
       unsubmitted answer, it shows a confirm dialog instead and
       returns undefined, deferring the real switch to whether the
       user confirms. Focus isn't restored in that case; the next
       Up/Down or click still works, it just doesn't pick up exactly
       where this one left off. */
    var result = goToQuestion(qid);
    if (!result || typeof result.then !== "function") {
      return result;
    }

    return result.then(function () {
      var rows = planList.querySelectorAll(".tree-question-row");
      var row = Array.prototype.find.call(rows, function (r) {
        return r.dataset.qid === qid;
      });
      if (row) {
        row.focus();
        row.scrollIntoView({ block: "nearest" });
      }
    });
  }

  function showFeedback(result) {
    /* Render a submit() result: correct/incorrect styling, the
       feedback text, and the same mastery wording session.py's CLI
       flow uses ("Mastery progress: n/mastery..." / "★ Mastered..!").

       The button reads "Next question" (and actually advances)
       whenever result.advance says so -- mastered, or correct with a
       fresher pool sibling now recommended ahead of this question
       (see warm_set() in session.py, which is what makes next_
       question() prefer that sibling instead of this same question
       twice in a row). Otherwise it's still the *same* question, so
       it reads "Try again" and just clears the feedback card, leaving
       the editor's contents untouched rather than silently resetting
       them -- always true for an incorrect answer, and for a correct
       one with no better alternative available yet. */
    feedbackResult.hidden = false;
    feedbackResult.classList.toggle("incorrect", !result.correct);
    feedbackIcon.textContent = result.correct ? "✓" : "✕";

    if (!result.correct) {
      // Checked before result.mastered: under practice_mode, mastered
      // is permanent (session.mastered()) once any attempt was ever
      // correct, so a later incorrect attempt on an already-mastered
      // question still reports mastered=true -- that must not read
      // as "Correct!" for this submission.
      feedbackVerdict.textContent = "Incorrect.";
      feedbackDetail.textContent = result.feedback || "";
    } else if (result.mastered) {
      feedbackVerdict.textContent = "Correct!";
      feedbackDetail.textContent = "★ Mastered " + current.title + "!";
    } else {
      feedbackVerdict.textContent = "Correct!";
      feedbackDetail.textContent =
        "Mastery progress: " +
        result.streak +
        "/" +
        result.mastery +
        " correct in a row.";
    }

    feedbackSolution.hidden = !result.solution;
    if (result.solution) {
      /* Raw Python source, not prose -- textContent (not
         renderPromptHtml) so real code is shown verbatim: a literal
         "<" stays safe without manual escaping, and "**"/"*" in the
         source (exponentiation, multiplication) can't be misread as
         Markdown emphasis the way running it through the prompt
         renderer would. <pre> preserves indentation/newlines with no
         white-space:pre-wrap needed. */
      feedbackSolutionCode.textContent = result.solution;
    }

    feedbackLearnMore.hidden = !result.learn_more;
    if (result.learn_more) {
      feedbackLearnMore.innerHTML = renderPromptHtml(result.learn_more);
      renderMath(feedbackLearnMore);
    } else {
      feedbackLearnMore.innerHTML = "";
    }

    var advancing = result.advance;
    nextBtn.textContent = advancing ? "Next question" : "Try again";
    nextBtn.dataset.mode = advancing ? "next" : "retry";
    nextBtn.hidden = false;
  }

  submitBtn.addEventListener("click", function () {
    if (!current) {
      return;
    }

    var qid = current.id;
    var response = collectResponse();
    submitBtn.disabled = true;
    setAnswerDirty(false); // it's been submitted, whatever the result

    callApi("submit", qid, response)
      .then(function (result) {
        showFeedback(result);
        return refreshPlan();
      })
      .finally(function () {
        submitBtn.disabled = false;
      })
      .catch(function () {}); // already shown via callApi's banner
  });

  nextBtn.addEventListener("click", function () {
    if (nextBtn.dataset.mode === "retry") {
      /* Same question -- just clear the feedback card and let the
         student revise/resubmit; no re-fetch, so nothing in the
         editor is touched. */
      feedbackResult.hidden = true;
      nextBtn.hidden = true;
      submitBtn.disabled = false;
      return;
    }

    goToQuestion(null);
  });

  // ---- generic confirm dialog (force-retry prompts, delete-plan) ----

  var confirmOverlay = document.getElementById("confirmOverlay");
  var confirmMessage = document.getElementById("confirmMessage");
  var pendingConfirm = null;

  function showConfirm(message, onConfirm) {
    /* A reusable yes/no prompt -- used for the "this would discard
       unsaved goals"/"this plan already exists" force-retry case,
       and for a client-side-only delete confirmation (the CLI needs
       no --force to delete a plan, but a GUI click should still ask,
       since typing the command *is* the confirmation on the CLI and
       a click isn't). */
    confirmMessage.textContent = message;
    pendingConfirm = onConfirm;
    confirmOverlay.hidden = false;
  }

  function hideConfirm() {
    pendingConfirm = null;
    confirmOverlay.hidden = true;
  }

  document.getElementById("confirmCancel").addEventListener("click", hideConfirm);
  document.getElementById("confirmOk").addEventListener("click", function () {
    var action = pendingConfirm;
    hideConfirm();
    if (action) {
      action();
    }
  });

  // ---- generic info dialog (one OK button, nothing to confirm) ----

  var infoOverlay = document.getElementById("infoOverlay");
  var infoMessage = document.getElementById("infoMessage");

  function showInfo(message) {
    /* A one-button, acknowledge-only dialog -- used for the
       code_handwritten shortfall report after Apply, where there's
       nothing to confirm or cancel, just something to read. Supports
       multi-line text via white-space: pre-wrap (see style.css's
       .info-message rule). */
    infoMessage.textContent = message;
    infoOverlay.hidden = false;
  }

  document.getElementById("infoOk").addEventListener("click", function () {
    infoOverlay.hidden = true;
  });

  // ---- plan/goal management ----

  var planModal = document.getElementById("planModal");
  var goalList = document.getElementById("goalList");
  var goalInput = document.getElementById("goalInput");
  var goalError = document.getElementById("goalError");
  var savedPlanList = document.getElementById("savedPlanList");
  var copyPlanSrcSelect = document.getElementById("copyPlanSrcSelect");
  var copyPlanDstInput = document.getElementById("copyPlanDstInput");
  var copyPlanError = document.getElementById("copyPlanError");
  var newPlanNameInput = document.getElementById("newPlanNameInput");
  var newPlanError = document.getElementById("newPlanError");
  var planNameInput = document.getElementById("planNameInput");
  var planSaveError = document.getElementById("planSaveError");

  function refreshMain() {
    /* Goal/plan changes can change what's being practiced -- re-fetch
       the actual practice-loop state, not just the modal's own
       lists. If there's an unsubmitted draft, loadQuestion() would
       silently replace it (same question or not), so confirm first --
       the modal's own lists already reflect the change regardless;
       only the practice view waits on this. */
    if (answerDirty) {
      showConfirm(
        "You have an unsubmitted answer. Continue and discard it?",
        function () {
          loadQuestion().then(refreshPlan);
        }
      );
      return;
    }

    return loadQuestion().then(refreshPlan);
  }

  function renderGoalList(goals) {
    if (!goals.length) {
      goalList.innerHTML = '<p class="plan-empty">No goals set.</p>';
      return;
    }

    goalList.innerHTML = goals
      .map(function (g) {
        return (
          '<div class="goal-row"><span>' +
          escapeHtml(g) +
          '</span><button class="icon-btn remove-goal-btn" data-name="' +
          escapeHtml(g) +
          '" title="Remove">✕</button></div>'
        );
      })
      .join("");
  }

  function renderSavedPlanList(plans) {
    if (!plans.length) {
      savedPlanList.innerHTML =
        '<p class="plan-empty">No saved plans yet.</p>';
      return;
    }

    savedPlanList.innerHTML = plans
      .map(function (p) {
        return (
          '<div class="saved-plan-row' +
          (p.active ? " active" : "") +
          '"><div><span class="saved-plan-name">' +
          escapeHtml(p.name) +
          (p.active ? '<span class="active-badge">active</span>' : "") +
          '</span><div class="saved-plan-goals">' +
          (escapeHtml(p.goals.join(", ")) || "(no goals)") +
          '</div></div><div class="saved-plan-actions">' +
          '<button class="btn use-plan-btn" data-name="' +
          escapeHtml(p.name) +
          '"' +
          (p.active ? " disabled" : "") +
          ">Use</button>" +
          '<button class="icon-btn delete-plan-btn" data-name="' +
          escapeHtml(p.name) +
          '" title="Delete">✕</button></div></div>'
        );
      })
      .join("");
  }

  function renderCopyPlanOptions(plans) {
    /* Populates the "Copy plan" SRC dropdown from the same
       saved-plans list already fetched for "Saved plans" -- a
       <select> over free text avoids a typo'd SRC name silently
       resolving to nothing. */
    copyPlanSrcSelect.innerHTML = plans
      .map(function (p) {
        return (
          '<option value="' +
          escapeHtml(p.name) +
          '">' +
          escapeHtml(p.name) +
          "</option>"
        );
      })
      .join("");
  }

  function refreshModalLists() {
    return Promise.all([
      callApi("get_goals").then(renderGoalList),
      callApi("get_plans").then(function (plans) {
        renderSavedPlanList(plans);
        renderCopyPlanOptions(plans);
      }),
    ]);
  }

  function openPlanModal() {
    goalError.hidden = true;
    copyPlanError.hidden = true;
    newPlanError.hidden = true;
    planSaveError.hidden = true;
    goalInput.value = "";
    copyPlanDstInput.value = "";
    newPlanNameInput.value = "";
    planNameInput.value = "";
    planModal.hidden = false;
    refreshModalLists();
  }

  document.getElementById("changePlan").addEventListener("click", openPlanModal);

  function closePlanModal() {
    planModal.hidden = true;
  }

  document.getElementById("planModalClose").addEventListener("click", closePlanModal);
  document.getElementById("planModalDone").addEventListener("click", closePlanModal);

  document.getElementById("goalAddBtn").addEventListener("click", function () {
    var name = goalInput.value.trim();
    if (!name) {
      return;
    }

    callApi("add_goal", name).then(function (result) {
      if (result.ok) {
        goalInput.value = "";
        goalError.hidden = true;
        refreshModalLists();
        refreshMain();
      } else {
        goalError.textContent = result.error;
        goalError.hidden = false;
      }
    });
  });

  goalList.addEventListener("click", function (e) {
    var btn = e.target.closest(".remove-goal-btn");
    if (!btn) {
      return;
    }

    callApi("remove_goal", btn.dataset.name).then(function () {
      refreshModalLists();
      refreshMain();
    });
  });

  document.getElementById("copyPlanBtn").addEventListener("click", function () {
    var src = copyPlanSrcSelect.value;
    var dst = copyPlanDstInput.value.trim();
    if (!src || !dst) {
      return;
    }

    function attempt(force) {
      callApi("copy_plan", src, dst, force).then(function (result) {
        if (result.ok) {
          copyPlanDstInput.value = "";
          copyPlanError.hidden = true;
          refreshModalLists();
          refreshMain();
        } else if (result.needs_force) {
          showConfirm(result.error + " Overwrite it?", function () {
            attempt(true);
          });
        } else {
          copyPlanError.textContent = result.error;
          copyPlanError.hidden = false;
        }
      });
    }

    attempt(false);
  });

  document.getElementById("newPlanBtn").addEventListener("click", function () {
    /* Always starts empty and switches to it -- distinct from "Save
       current goals as...", which persists whatever's already set.
       This is the natural action for "I already have a plan active
       and want to start a different one from scratch." */
    var name = newPlanNameInput.value.trim();
    if (!name) {
      return;
    }

    function attempt(force) {
      callApi("new_plan", name, force).then(function (result) {
        if (result.ok) {
          newPlanNameInput.value = "";
          newPlanError.hidden = true;
          refreshModalLists();
          refreshMain();
        } else if (result.needs_force) {
          showConfirm(result.error + " Continue anyway?", function () {
            attempt(true);
          });
        } else {
          newPlanError.textContent = result.error;
          newPlanError.hidden = false;
        }
      });
    }

    attempt(false);
  });

  document.getElementById("savePlanBtn").addEventListener("click", function () {
    var name = planNameInput.value.trim();
    if (!name) {
      return;
    }

    function attempt(force) {
      callApi("save_plan", name, force).then(function (result) {
        if (result.ok) {
          planNameInput.value = "";
          planSaveError.hidden = true;
          refreshModalLists();
        } else if (result.needs_force) {
          showConfirm(result.error + " Overwrite it?", function () {
            attempt(true);
          });
        } else {
          planSaveError.textContent = result.error;
          planSaveError.hidden = false;
        }
      });
    }

    attempt(false);
  });

  savedPlanList.addEventListener("click", function (e) {
    var useBtn = e.target.closest(".use-plan-btn");
    var deleteBtn = e.target.closest(".delete-plan-btn");

    if (useBtn) {
      var name = useBtn.dataset.name;

      function attempt(force) {
        callApi("use_plan", name, force).then(function (result) {
          if (result.ok) {
            /* Stays open on purpose: switching a plan active is a
               reasonable point to immediately keep editing goals,
               without reopening the modal. "Done" (or the X) closes
               it explicitly. Refresh the modal's own lists too, since
               "Current goals" now belongs to the newly active plan. */
            refreshModalLists();
            refreshMain();
          } else if (result.needs_force) {
            showConfirm(result.error + " Switch anyway?", function () {
              attempt(true);
            });
          } else {
            showError(result.error);
          }
        });
      }

      attempt(false);
    } else if (deleteBtn) {
      var deleteName = deleteBtn.dataset.name;
      showConfirm("Delete plan \"" + deleteName + "\"? This can't be undone.", function () {
        callApi("delete_plan", deleteName).then(function (result) {
          if (result.ok) {
            refreshModalLists();
          } else {
            showError(result.error);
          }
        });
      });
    }
  });

  // ---- settings (module search directories, home switching) ----

  var settingsModal = document.getElementById("settingsModal");
  var settingsCurrentHome = document.getElementById("settingsCurrentHome");
  var settingsHomePath = document.getElementById("settingsHomePath");
  var settingsHomeError = document.getElementById("settingsHomeError");
  var moduleDirList = document.getElementById("moduleDirList");
  var includeBundledCheckbox = document.getElementById(
    "includeBundledCheckbox"
  );
  var moduleSettingsError = document.getElementById("moduleSettingsError");
  var practiceModeToggle = document.getElementById("practiceModeToggle");
  var practiceModeOptions = practiceModeToggle.querySelectorAll(
    ".segmented-option"
  );
  var practiceModeSettingsError = document.getElementById(
    "practiceModeSettingsError"
  );
  var masteryOverrideLabel = document.getElementById("masteryOverrideLabel");
  var masteryOverrideInput = document.getElementById("masteryOverrideInput");
  var requireFullPoolsCheckbox = document.getElementById(
    "requireFullPoolsCheckbox"
  );
  var masterySettingsError = document.getElementById("masterySettingsError");
  var mcRandomizeCheckbox = document.getElementById("mcRandomizeCheckbox");
  var mcRandomizeSettingsError = document.getElementById(
    "mcRandomizeSettingsError"
  );
  var learnMoreOnWrongCheckbox = document.getElementById(
    "learnMoreOnWrongCheckbox"
  );
  var learnMoreOnRightCheckbox = document.getElementById(
    "learnMoreOnRightCheckbox"
  );
  var learnMoreSettingsError = document.getElementById(
    "learnMoreSettingsError"
  );
  var codeHandwrittenList = document.getElementById("codeHandwrittenList");
  var codeHandwrittenConceptSelect = document.getElementById(
    "codeHandwrittenConceptSelect"
  );
  var codeHandwrittenAddBtn = document.getElementById("codeHandwrittenAddBtn");
  var codeHandwrittenApplyAllUnconfiguredBtn = document.getElementById(
    "codeHandwrittenApplyAllUnconfiguredBtn"
  );
  var codeHandwrittenEditor = document.getElementById("codeHandwrittenEditor");
  var codeHandwrittenEditorLabel = document.getElementById(
    "codeHandwrittenEditorLabel"
  );
  var codeHandwrittenCountInput = document.getElementById(
    "codeHandwrittenCountInput"
  );
  var codeHandwrittenSaveRowBtn = document.getElementById(
    "codeHandwrittenSaveRowBtn"
  );
  var codeHandwrittenCancelRowBtn = document.getElementById(
    "codeHandwrittenCancelRowBtn"
  );
  var codeSettingsError = document.getElementById("codeSettingsError");
  var minSimilarityInput = document.getElementById("minSimilarityInput");
  var minSimilaritySettingsError = document.getElementById(
    "minSimilaritySettingsError"
  );
  var typeMixList = document.getElementById("typeMixList");
  var typeMixConceptSelect = document.getElementById("typeMixConceptSelect");
  var typeMixAddBtn = document.getElementById("typeMixAddBtn");
  var typeMixApplyAllUnconfiguredBtn = document.getElementById(
    "typeMixApplyAllUnconfiguredBtn"
  );
  var typeMixEditor = document.getElementById("typeMixEditor");
  var typeMixEditorLabel = document.getElementById("typeMixEditorLabel");
  var typeMixEditorRows = document.getElementById("typeMixEditorRows");
  var typeMixSaveRowBtn = document.getElementById("typeMixSaveRowBtn");
  var typeMixCancelRowBtn = document.getElementById("typeMixCancelRowBtn");
  var typeMixSettingsError = document.getElementById("typeMixSettingsError");

  // Each [info icon button id, its collapsible .modal-note id] pair --
  // see wireInfoToggles()/collapseInfoNotes() below.
  var INFO_TOGGLES = [
    ["practiceModeInfoBtn", "practiceModeNote"],
    ["mcRandomizeInfoBtn", "mcRandomizeNote"],
    ["codeSettingsInfoBtn", "codeSettingsNote"],
    ["similarityInfoBtn", "similarityNote"],
    ["typeMixInfoBtn", "typeMixNote"],
  ];

  function wireInfoToggles() {
    /* Each small "i" icon toggles its own note's `hidden` attribute
       in place -- not a floating popover -- so revealed text simply
       pushes later content down rather than risking being clipped by
       this modal's own scrollable edges. A plain <button> gets
       keyboard activation (Enter/Space) for free, so this needs no
       separate accessibility work. */
    INFO_TOGGLES.forEach(function (pair) {
      var btn = document.getElementById(pair[0]);
      var note = document.getElementById(pair[1]);

      btn.addEventListener("click", function () {
        var opening = note.hidden;
        note.hidden = !opening;
        btn.setAttribute("aria-expanded", opening ? "true" : "false");
      });
    });
  }

  function collapseInfoNotes() {
    /* Every info note starts collapsed each time the modal opens --
       matching every other per-field error/dirty reset already done
       in openSettingsModal() below -- rather than remembering
       whichever ones happened to be left open on a previous visit. */
    INFO_TOGGLES.forEach(function (pair) {
      document.getElementById(pair[1]).hidden = true;
      document.getElementById(pair[0]).setAttribute("aria-expanded", "false");
    });
  }

  wireInfoToggles();

  var pendingHomePath = null; // chosen via "Choose…", not yet switched to
  var stagedModulePaths = []; // mirrors the saved module.path list --
  // applied immediately on every add/remove, never staged (see
  // applyModuleSettingsNow() below)
  var practiceModeSettingsDirty = false; // same, for the mode toggle
  var masterySettingsDirty = false; // same, for the mastery/pools section
  var mcRandomizeSettingsDirty = false; // same, for the mc-randomize checkbox
  var learnMoreSettingsDirty = false; // same, for the learn-more checkboxes
  var codeSettingsDirty = false; // same, for the code-questions section
  var minSimilaritySettingsDirty = false; // same, for the min-similarity field
  var typeMixSettingsDirty = false; // same, for the type-mix section
  var stagedCodeHandwritten = {}; // {concept: count}, count a
  // non-negative int or the literal "all", edited locally
  var codeHandwrittenEligibleCounts = {}; // {concept: int}, read-only
  // reference data fetched once per Settings-modal open, for the
  // concept picker and the list's "(of N eligible)" notes
  var codeHandwrittenShortfalls = {}; // {concept: {requested,
  // available}}, fetched once per Settings-modal open -- lets
  // applyCodeSettings() re-show the shortfall dialog on Apply even
  // when the section wasn't touched this session (see its own
  // comment), kept in sync with the freshest result after an actual
  // save
  var codeHandwrittenEditorConcept = null; // the concept the editor is
  // currently for, or the literal "__all_unconfigured__" -- read by
  // codeHandwrittenSaveRowBtn's handler
  var stagedTypeMix = {}; // {concept: {type: weight}}, edited locally
  var conceptTypeCounts = {}; // {concept: {type: count}}, read-only
  // reference data fetched once per Settings-modal open, for the
  // concept picker and the editor's per-type "(N available)" notes
  var typeMixEditorMode = null; // {kind: "concept", concept} or
  // {kind: "all-unconfigured"} -- which of the two add flows the open
  // editor is currently for, read by typeMixSaveRowBtn's handler to
  // decide whether to stage one concept's weights or many at once.

  function renderModuleDirList() {
    /* Render the staged (unsaved) module search directories -- a
       goal-row per path, index-addressed since a directory path isn't
       guaranteed unique the way a goal name is. */
    if (!stagedModulePaths.length) {
      moduleDirList.innerHTML =
        '<p class="plan-empty">No extra directories added.</p>';
      return;
    }

    moduleDirList.innerHTML = stagedModulePaths
      .map(function (p, i) {
        return (
          '<div class="goal-row"><span class="dir-path">' +
          escapeHtml(p) +
          '</span><button class="icon-btn remove-module-dir-btn" ' +
          'data-index="' +
          i +
          '" title="Remove">✕</button></div>'
        );
      })
      .join("");
  }

  function updateMasteryOverrideDisabledState() {
    /* Mastery override has no effect once Practice Mode is selected
       (one correct attempt always masters a question there) -- grey
       it out to make that visible, reflecting the *staged* toggle
       choice live, even before "Apply settings and exit" is clicked. */
    var disabled = practiceModeToggle.dataset.active === "practice";
    masteryOverrideInput.disabled = disabled;
    masteryOverrideLabel.classList.toggle("settings-disabled", disabled);
  }

  function setPracticeModeActive(value) {
    /* Set practiceModeToggle's active mode and keep its buttons'
       aria-checked in sync -- shared by the click handler and
       openSettingsModal's initial load from get_practice_mode. */
    practiceModeToggle.dataset.active = value;
    practiceModeOptions.forEach(function (opt) {
      opt.setAttribute("aria-checked", String(opt.dataset.value === value));
    });
  }

  function equalizeButtonWidths(group) {
    /* Forces every .segmented-option in group to the same width --
       the widest one's own natural width, so nothing clips -- which
       is what lets a plain 1fr/1fr grid still divide evenly even
       though .center-row shrink-wraps the control to its content
       instead of stretching it across the section. Must run after
       the Settings modal is actually visible: a [hidden] element's
       offsetWidth is 0, so measuring any earlier would equalize
       everything to zero. The two labels are static text, so this
       only needs to run once per modal open, not on every click. */
    var options = Array.prototype.slice.call(
      group.querySelectorAll(".segmented-option")
    );

    options.forEach(function (opt) {
      opt.style.width = "";
    });
    var maxWidth = Math.max.apply(
      Math,
      options.map(function (opt) {
        return opt.offsetWidth;
      })
    );
    options.forEach(function (opt) {
      opt.style.width = maxWidth + "px";
    });
  }

  function openSettingsModal() {
    settingsHomeError.hidden = true;
    moduleSettingsError.hidden = true;
    practiceModeSettingsError.hidden = true;
    masterySettingsError.hidden = true;
    mcRandomizeSettingsError.hidden = true;
    learnMoreSettingsError.hidden = true;
    codeSettingsError.hidden = true;
    minSimilaritySettingsError.hidden = true;
    typeMixSettingsError.hidden = true;
    pendingHomePath = null;
    settingsHomePath.value = "";
    setPracticeModeSettingsDirty(false);
    setMasterySettingsDirty(false);
    setMcRandomizeSettingsDirty(false);
    setLearnMoreSettingsDirty(false);
    setCodeSettingsDirty(false);
    setMinSimilaritySettingsDirty(false);
    setTypeMixSettingsDirty(false);
    closeCodeHandwrittenEditor();
    closeTypeMixEditor();
    collapseInfoNotes();
    settingsModal.hidden = false;
    equalizeButtonWidths(practiceModeToggle); // only valid once visible

    callApi("get_settings").then(function (s) {
      settingsCurrentHome.textContent = "Current: " + s.home;
      stagedModulePaths = s.module_paths.slice();
      includeBundledCheckbox.checked = s.include_bundled;
      renderModuleDirList();
    });

    callApi("get_practice_mode").then(function (s) {
      setPracticeModeActive(s.practice_mode ? "practice" : "proficiency");
      updateMasteryOverrideDisabledState();
    });

    callApi("get_mastery_settings").then(function (s) {
      masteryOverrideInput.value =
        s.mastery_override === null ? "" : s.mastery_override;
      requireFullPoolsCheckbox.checked = s.require_full_pools;
    });

    callApi("get_mc_randomize").then(function (s) {
      mcRandomizeCheckbox.checked = s.randomize_mc_choices;
    });

    callApi("get_learn_more_settings").then(function (s) {
      learnMoreOnWrongCheckbox.checked = s.learn_more_on_wrong;
      learnMoreOnRightCheckbox.checked = s.learn_more_on_right;
    });

    callApi("get_code_handwritten_settings").then(function (s) {
      stagedCodeHandwritten = s;
      renderCodeHandwrittenList();
    });

    callApi("get_code_handwritten_eligible_counts").then(function (s) {
      codeHandwrittenEligibleCounts = s;
      populateCodeHandwrittenConceptSelect();
      renderCodeHandwrittenList(); // re-render with eligible counts now in
    });

    callApi("get_handwritten_similarity_settings").then(function (s) {
      minSimilarityInput.value = s.min_similarity;
    });

    callApi("get_code_handwritten_shortfalls").then(function (s) {
      codeHandwrittenShortfalls = s;
    });

    callApi("get_type_mix_settings").then(function (s) {
      stagedTypeMix = s;
      renderTypeMixList();
    });

    callApi("get_concept_type_counts").then(function (s) {
      conceptTypeCounts = s;
      populateTypeMixConceptSelect();
    });
  }

  document
    .getElementById("settingsBtn")
    .addEventListener("click", openSettingsModal);

  function closeSettingsModal() {
    settingsModal.hidden = true;
  }

  function requestCloseSettingsModal() {
    /* Closing via the X -- unlike "Apply settings and exit" below --
       does not apply anything, so staged edits in either section (or
       a chosen-but-not-yet-switched-to home) would otherwise be
       silently thrown away, the same class of bug the practice
       view's answerDirty check exists to prevent for an unsubmitted
       answer.

       A standing code_handwritten shortfall is reported here too,
       the same as on Apply -- it's a problem with what's already
       saved, not something this particular discard-or-not decision
       creates or fixes, so it's shown regardless of which branch
       below is taken. */
    if (
      practiceModeSettingsDirty ||
      masterySettingsDirty ||
      mcRandomizeSettingsDirty ||
      learnMoreSettingsDirty ||
      codeSettingsDirty ||
      minSimilaritySettingsDirty ||
      typeMixSettingsDirty ||
      pendingHomePath
    ) {
      showConfirm(
        "You have unsaved settings changes. Continue and discard them?",
        function () {
          /* The user just explicitly chose to discard these -- clear
             every staged flag so a later app-exit doesn't ask about
             the same already-discarded changes all over again.
             Module settings aren't staged any more, so there's
             nothing of theirs to clear here. Every flag checked
             above gets cleared here too -- practiceModeSettingsDirty
             was previously checked but never cleared, a real gap
             that would have re-prompted about an already-discarded
             practice/proficiency toggle on the very next open+close. */
          setPracticeModeSettingsDirty(false);
          setMasterySettingsDirty(false);
          setMcRandomizeSettingsDirty(false);
          setLearnMoreSettingsDirty(false);
          setCodeSettingsDirty(false);
          setMinSimilaritySettingsDirty(false);
          setTypeMixSettingsDirty(false);
          pendingHomePath = null;
          showCodeHandwrittenShortfallsIfAny(codeHandwrittenShortfalls);
          closeSettingsModal();
        }
      );
      return;
    }

    showCodeHandwrittenShortfallsIfAny(codeHandwrittenShortfalls);
    closeSettingsModal();
  }

  document
    .getElementById("settingsModalClose")
    .addEventListener("click", requestCloseSettingsModal);

  // ---- About modal ----

  var aboutModal = document.getElementById("aboutModal");
  var aboutName = document.getElementById("aboutName");
  var aboutVersion = document.getElementById("aboutVersion");
  var aboutCondaEnv = document.getElementById("aboutCondaEnv");
  var aboutCredits = document.getElementById("aboutCredits");
  var aboutLicense = document.getElementById("aboutLicense");

  function openAboutModal() {
    /* Pure read-only display -- no staged edits, so no discard-
       confirm needed on close, unlike Settings. Credits is ordinary
       prose (hand-wrapped in docs/credits.rst's own source, the same
       convention question prompts use), so it's run through the same
       renderPromptHtml() paragraph-reflow logic rather than shown
       verbatim; the license text is shown exactly as the LICENSE
       file has it, via .textContent plus CSS white-space: pre-wrap,
       since that's an intentionally-formatted document, not
       hand-wrapped prose meant to reflow. The conda environment line
       is the same pairing `pblearn env` reports on the command line
       -- see get_about()'s own docstring. */
    aboutModal.hidden = false;
    callApi("get_about").then(function (about) {
      aboutName.textContent = about.name;
      aboutVersion.textContent = "Version " + about.version;
      aboutCondaEnv.textContent = about.conda_env_name
        ? about.conda_env_name + " (" + about.conda_env_path + ")"
        : "Not running inside a conda environment.";
      aboutCredits.innerHTML = renderPromptHtml(about.credits);
      aboutLicense.textContent = about.license;
    });
  }

  document.getElementById("aboutBtn").addEventListener("click", openAboutModal);

  // ---- certificate (locked clones only) ----

  document
    .getElementById("certificateBtn")
    .addEventListener("click", function () {
      callApi("generate_certificate").then(function (result) {
        if (!result.ok) {
          showError(result.error);
          return;
        }
        if (result.path) {
          showStatus("Certificate saved to " + result.path);
        }
        // A null path means the save dialog was cancelled -- nothing
        // to say.
      });
    });

  function closeAboutModal() {
    aboutModal.hidden = true;
  }

  document
    .getElementById("aboutModalClose")
    .addEventListener("click", closeAboutModal);
  document
    .getElementById("aboutModalDone")
    .addEventListener("click", closeAboutModal);

  // ---- help ----

  var helpModal = document.getElementById("helpModal");
  var helpModalMessage = document.getElementById("helpModalMessage");

  document.getElementById("helpBtn").addEventListener("click", function () {
    /* open_docs() checks real reachability first (a short, timeout-
       bounded request against the docs URL itself), so this only
       ever opens the browser once that's confirmed to work --
       callApi() already wraps the wait in the busy cursor. Nothing
       pops up on success; the browser opening is feedback enough.
       This modal only ever appears for the one failure case. */
    callApi("open_docs").then(function (result) {
      if (!result.ok) {
        helpModalMessage.textContent =
          "Internet access is needed to view pblearn's documentation.";
        helpModal.hidden = false;
      }
    });
  });

  function closeHelpModal() {
    helpModal.hidden = true;
  }

  document
    .getElementById("helpModalClose")
    .addEventListener("click", closeHelpModal);
  document
    .getElementById("helpModalDone")
    .addEventListener("click", closeHelpModal);

  // ---- mint clones ----

  var mintModal = document.getElementById("mintModal");
  var mintOutDirPath = document.getElementById("mintOutDirPath");
  var mintCountInput = document.getElementById("mintCountInput");
  var mintZipCheckbox = document.getElementById("mintZipCheckbox");
  var mintPasswordsPath = document.getElementById("mintPasswordsPath");
  var mintNoPasswordCheckbox = document.getElementById(
    "mintNoPasswordCheckbox"
  );
  var mintChoosePasswordsBtn = document.getElementById(
    "mintChoosePasswordsBtn"
  );
  var mintError = document.getElementById("mintError");
  var mintResultSection = document.getElementById("mintResultSection");
  var mintResultList = document.getElementById("mintResultList");
  var mintRosterNote = document.getElementById("mintRosterNote");
  var mintResultText = null; // the currently-shown result, plain
  // text, for "Download as text" below -- null whenever the result
  // section is hidden (nothing valid to download yet).

  function openMintModal() {
    /* Pure "run an action" utility like Verify -- no staged edits
       that closing without saving would lose, so no discard-confirm
       needed. Resets every field and any previous result on each
       open, so a stale result from a prior mint run never lingers
       into the next one. */
    mintOutDirPath.value = "";
    mintCountInput.value = "1";
    mintCountInput.disabled = false;
    mintZipCheckbox.checked = false;
    mintPasswordsPath.value = "";
    mintNoPasswordCheckbox.checked = false;
    mintPasswordsPath.disabled = false;
    mintChoosePasswordsBtn.disabled = false;
    mintError.hidden = true;
    mintResultSection.hidden = true;
    mintResultList.innerHTML = "";
    mintRosterNote.textContent = "";
    mintResultText = null;
    mintModal.hidden = false;
  }

  document.getElementById("mintBtn").addEventListener("click", openMintModal);

  function closeMintModal() {
    mintModal.hidden = true;
  }

  document
    .getElementById("mintModalClose")
    .addEventListener("click", closeMintModal);
  document
    .getElementById("mintModalDone")
    .addEventListener("click", closeMintModal);

  document
    .getElementById("mintChooseOutDirBtn")
    .addEventListener("click", function () {
      callApi("pick_directory").then(function (path) {
        if (path === null) {
          return; // dialog was cancelled
        }
        mintOutDirPath.value = path;
      });
    });

  mintNoPasswordCheckbox.addEventListener("change", function () {
    /* A passwords file is meaningless once every clone in the batch
       gets the same fixed empty password instead -- mint.mint_clones
       itself rejects the combination, but disabling the picker here
       keeps the UI from ever offering an invalid combination in the
       first place, rather than only catching it server-side. Count
       is pinned to 1 and disabled too: the whole point of a
       no-password clone is one bundle copied as many times as
       wanted outside pblearn, not minting several distinct bundles
       that would each separately need to be copied. */
    var noPassword = mintNoPasswordCheckbox.checked;
    mintPasswordsPath.disabled = noPassword;
    mintChoosePasswordsBtn.disabled = noPassword;
    mintCountInput.disabled = noPassword;
    if (noPassword) {
      mintPasswordsPath.value = "";
      mintCountInput.value = "1";
    }
  });

  document
    .getElementById("mintChoosePasswordsBtn")
    .addEventListener("click", function () {
      callApi("pick_file", [
        "Text files (*.txt)",
        "All files (*.*)",
      ]).then(function (path) {
        if (path === null) {
          return; // dialog was cancelled
        }
        mintPasswordsPath.value = path;
      });
    });

  document
    .getElementById("mintRunBtn")
    .addEventListener("click", function () {
      var outDir = mintOutDirPath.value.trim();
      var rawCount = mintCountInput.value.trim();

      if (!outDir) {
        mintError.textContent = "Choose an output directory.";
        mintError.hidden = false;
        mintResultSection.hidden = true;
        mintResultText = null;
        return;
      }

      /* Mirrors masteryOverrideInput's own whole-number-only check --
         this field isn't restricted to whole numbers by the browser
         alone either. */
      if (!/^\d+$/.test(rawCount) || parseInt(rawCount, 10) < 1) {
        mintError.textContent =
          "Number of clones must be a whole number of 1 or more.";
        mintError.hidden = false;
        mintResultSection.hidden = true;
        mintResultText = null;
        return;
      }

      var count = parseInt(rawCount, 10);
      var noPassword = mintNoPasswordCheckbox.checked;
      var passwordsFile = noPassword
        ? null
        : mintPasswordsPath.value.trim() || null;

      callApi(
        "mint_clones",
        count,
        outDir,
        mintZipCheckbox.checked,
        passwordsFile,
        noPassword
      ).then(function (result) {
        if (!result.ok) {
          mintError.textContent = result.error;
          mintError.hidden = false;
          mintResultSection.hidden = true;
          mintResultText = null;
          return;
        }

        mintError.hidden = true;

        mintResultList.innerHTML = result.rows
          .map(function (row) {
            return (
              '<div class="goal-row"><span class="dir-path">' +
              escapeHtml(row.clone_id) +
              (row.password === null
                ? "  (no password)"
                : "  password: " + escapeHtml(row.password)) +
              "</span></div>"
            );
          })
          .join("");
        mintRosterNote.textContent = "Roster: " + result.roster_path;

        /* The same list, as one plain-text block -- what "Download
           as text" below saves, mirroring pblearn mint's own CLI
           output. */
        mintResultText =
          "Minted " +
          result.rows.length +
          " clone(s) under " +
          outDir +
          ":\n" +
          result.rows
            .map(function (row) {
              return (
                "  " +
                row.clone_id +
                (row.password === null
                  ? "  (no password)"
                  : "  password: " + row.password)
              );
            })
            .join("\n") +
          "\nRoster: " +
          result.roster_path;

        mintResultSection.hidden = false;
      });
    });

  document
    .getElementById("mintDownloadTextBtn")
    .addEventListener("click", function () {
      if (!mintResultText) {
        return;
      }

      callApi(
        "save_text_file",
        mintResultText,
        "pblearn-mint-results.txt"
      ).then(function (result) {
        if (!result.ok) {
          mintError.textContent = result.error;
          mintError.hidden = false;
          return;
        }
        if (result.path) {
          showStatus("Results saved to " + result.path);
        }
        // A null path means the save dialog was cancelled -- nothing
        // to say.
      });
    });

  // ---- verify a certificate ----

  var verifyModal = document.getElementById("verifyModal");
  var verifyQueueList = document.getElementById("verifyQueueList");
  var verifyEnvelopeInput = document.getElementById("verifyEnvelopeInput");
  var verifyRosterPath = document.getElementById("verifyRosterPath");
  var verifyError = document.getElementById("verifyError");
  var verifyResultSection = document.getElementById("verifyResultSection");
  var verifyResultList = document.getElementById("verifyResultList");

  var verifyQueue = []; // {label, envelope, error} -- staged
  // certificates to verify; error set (envelope null) means this
  // one already failed to decode when it was picked, so it becomes
  // a failed result directly, with no verify_certificate call at all.
  var verifyPastedCount = 0; // numbers successive "Pasted
  // certificate N" labels as they're added.
  var verifyResults = null; // the last "Verify all" run's results,
  // for the two download buttons below -- null until a run
  // completes, so neither can download stale or nonexistent data.

  function renderVerifyQueueList() {
    /* Mirrors renderModuleDirList()'s own shape -- a removable row
       per queued certificate, index-addressed the same way. */
    if (!verifyQueue.length) {
      verifyQueueList.innerHTML =
        '<p class="plan-empty">No certificates added yet.</p>';
      return;
    }

    verifyQueueList.innerHTML = verifyQueue
      .map(function (entry, i) {
        var label = escapeHtml(entry.label);
        if (entry.error) {
          label += " (won't decode)";
        }
        return (
          '<div class="goal-row"><span class="dir-path">' +
          label +
          '</span><button class="icon-btn remove-verify-queue-btn" ' +
          'data-index="' +
          i +
          '" title="Remove">✕</button></div>'
        );
      })
      .join("");
  }

  function openVerifyModal() {
    /* Pure read-only utility, like About -- no staged edits that
       closing without saving would lose, so no discard-confirm
       needed. Resets the queue, every field, and any previous
       results on each open, so nothing from a prior batch lingers
       into the next one. */
    verifyQueue = [];
    verifyPastedCount = 0;
    verifyEnvelopeInput.value = "";
    verifyRosterPath.value = "";
    verifyError.hidden = true;
    verifyResultSection.hidden = true;
    verifyResultList.innerHTML = "";
    verifyResults = null;
    renderVerifyQueueList();
    verifyModal.hidden = false;
  }

  document
    .getElementById("verifyBtn")
    .addEventListener("click", openVerifyModal);

  function closeVerifyModal() {
    verifyModal.hidden = true;
  }

  document
    .getElementById("verifyModalClose")
    .addEventListener("click", closeVerifyModal);
  document
    .getElementById("verifyModalDone")
    .addEventListener("click", closeVerifyModal);

  document
    .getElementById("verifyChooseBadgeBtn")
    .addEventListener("click", function () {
      callApi("pick_certificate_files").then(function (rows) {
        rows.forEach(function (row) {
          verifyQueue.push({
            label: row.path.split(/[\\/]/).pop(),
            envelope: row.envelope,
            error: row.error,
          });
        });
        renderVerifyQueueList();
      });
    });

  document
    .getElementById("verifyAddPastedBtn")
    .addEventListener("click", function () {
      var envelope = verifyEnvelopeInput.value.trim();
      if (!envelope) {
        return;
      }

      verifyPastedCount += 1;
      verifyQueue.push({
        label: "Pasted certificate " + verifyPastedCount,
        envelope: envelope,
        error: null,
      });
      verifyEnvelopeInput.value = "";
      renderVerifyQueueList();
    });

  verifyQueueList.addEventListener("click", function (e) {
    var btn = e.target.closest(".remove-verify-queue-btn");
    if (!btn) {
      return;
    }

    verifyQueue.splice(Number(btn.dataset.index), 1);
    renderVerifyQueueList();
  });

  document
    .getElementById("verifyChooseRosterBtn")
    .addEventListener("click", function () {
      callApi("pick_file", [
        "JSON files (*.json)",
        "All files (*.*)",
      ]).then(function (path) {
        if (path === null) {
          return; // dialog was cancelled
        }
        verifyRosterPath.value = path;
      });
    });

  function formatMasteredConceptsText(nodes, prefix, root) {
    /* Mirrors verify.py's own render_mastered_concepts exactly
       (box-drawing characters and all), so the GUI's result reads
       identically to `pblearn verify`'s own output -- and, since
       it's plain text, is trivially selectable and downloadable as
       one coherent block rather than scattered across styled HTML
       elements. */
    var lines = [];

    nodes.forEach(function (node, i) {
      var last = i === nodes.length - 1;
      var branch = root ? "" : last ? "└─ " : "├─ ";
      var label = node.name;
      if (node.repeat) {
        label += "  ↑ shown above";
      }

      lines.push(prefix + branch + label);

      if (!node.repeat) {
        var cont = root ? "" : last ? "   " : "│  ";
        lines = lines.concat(
          formatMasteredConceptsText(node.children || [], prefix + cont, false)
        );
      }
    });

    return lines;
  }

  function formatVerifyResultText(payload) {
    /* payload is the certificate's own signed claim (see
       badge.build_payload) -- the same data pblearn verify's CLI
       output is built from, formatted the same way here so the two
       match line for line. */
    var lines = ["Valid certificate for clone " + payload.clone_id];
    if (payload.practice_mode) {
      lines.push(
        "  ⚠ PRACTICE MODE -- earned under relaxed mastery " +
          "rules, not a proficiency claim"
      );
    }
    lines.push(
      "  plan: " + payload.plan_id,
      "  signed: " + new Date(payload.timestamp * 1000).toLocaleString(),
      "  mastered (" +
        payload.mastered.length +
        "): " +
        payload.mastered.join(", ")
    );

    var conceptTree = payload.mastered_concepts || [];
    if (conceptTree.length) {
      lines.push("  fully mastered concepts (end to start):");
      formatMasteredConceptsText(conceptTree, "", true).forEach(function (
        line
      ) {
        lines.push("    " + line);
      });
    }

    var settings = payload.settings || {};
    var settingsKeys = Object.keys(settings).sort();
    if (settingsKeys.length) {
      lines.push("  settings this was earned under:");
      settingsKeys.forEach(function (key) {
        lines.push("    " + key + ": " + settings[key]);
      });
    }

    return lines.join("\n");
  }

  function renderVerifyResultList(results) {
    /* For a single, successful result, show the same full detail
       the single-certificate flow always showed (mastered list,
       concept tree, settings) -- requested back directly, since a
       one-certificate check is the common case and shouldn't need
       a download just to see what was mastered. A single *failed*
       result has nothing more to show than its own error, so it
       falls through to the compact line below like any other
       failure. Once there's more than one result, the compact
       one-line-per-certificate summary is what scales; the full
       detail for each one still goes into the exported file. */
    if (results.length === 1 && results[0].ok) {
      var only = results[0];
      verifyResultList.innerHTML =
        '<pre class="verify-result">' +
        escapeHtml(only.label + "\n" + formatVerifyResultText(only.payload)) +
        "</pre>";
      return;
    }

    verifyResultList.innerHTML = results
      .map(function (r) {
        var text;
        if (r.ok) {
          text =
            "✓ " +
            escapeHtml(r.label) +
            " — " +
            escapeHtml(r.payload.plan_id) +
            " (" +
            r.payload.mastered.length +
            " mastered)";
        } else {
          text = "✗ " + escapeHtml(r.label) + " — " + escapeHtml(r.error);
        }
        return (
          '<div class="goal-row"><span class="dir-path">' +
          text +
          "</span></div>"
        );
      })
      .join("");
  }

  document
    .getElementById("verifyRunBtn")
    .addEventListener("click", function () {
      var rosterPath = verifyRosterPath.value.trim();

      if (!verifyQueue.length || !rosterPath) {
        /* Named specifically, not a blanket "add X and choose Y" --
           reported directly as misleading when only one of the two
           was actually missing. */
        var missing = [];
        if (!verifyQueue.length) {
          missing.push("add at least one certificate");
        }
        if (!rosterPath) {
          missing.push("choose a roster file");
        }
        verifyError.textContent = "Please " + missing.join(" and ") + ".";
        verifyError.hidden = false;
        verifyResultSection.hidden = true;
        verifyResults = null;
        return;
      }

      /* Each queued entry resolves to its own {label, ok, error,
         payload} -- an entry that already failed to decode when
         picked skips verify_certificate entirely and resolves
         straight to its failure, so it still shows up as a result
         row rather than being silently left out of the batch.
         Order doesn't matter here (nothing downstream is
         sequential), so Promise.all rather than a chain. */
      var checks = verifyQueue.map(function (entry) {
        if (entry.error) {
          return Promise.resolve({
            label: entry.label,
            ok: false,
            error: entry.error,
            payload: null,
          });
        }

        return callApi(
          "verify_certificate",
          entry.envelope,
          rosterPath
        ).then(function (result) {
          return {
            label: entry.label,
            ok: result.ok,
            error: result.error,
            payload: result.payload,
          };
        });
      });

      Promise.all(checks).then(function (results) {
        verifyError.hidden = true;
        verifyResults = results;
        renderVerifyResultList(results);
        verifyResultSection.hidden = false;
      });
    });

  document
    .getElementById("verifyDownloadTextBtn")
    .addEventListener("click", function () {
      if (!verifyResults) {
        return;
      }

      var text = verifyResults
        .map(function (r) {
          return r.ok
            ? r.label + "\n" + formatVerifyResultText(r.payload)
            : r.label + "\n  ERROR: " + r.error;
        })
        .join("\n\n");

      callApi(
        "save_text_file",
        text,
        "pblearn-verify-results.txt"
      ).then(function (result) {
        if (!result.ok) {
          verifyError.textContent = result.error;
          verifyError.hidden = false;
          return;
        }
        if (result.path) {
          showStatus("Results saved to " + result.path);
        }
        // A null path means the save dialog was cancelled -- nothing
        // to say.
      });
    });

  document
    .getElementById("verifyDownloadSheetBtn")
    .addEventListener("click", function () {
      if (!verifyResults) {
        return;
      }

      callApi(
        "save_verify_results_spreadsheet",
        verifyResults,
        "pblearn-verify-results.xlsx"
      ).then(function (result) {
        if (!result.ok) {
          verifyError.textContent = result.error;
          verifyError.hidden = false;
          return;
        }
        if (result.path) {
          showStatus("Results saved to " + result.path);
        }
      });
    });

  document
    .getElementById("settingsChooseHomeBtn")
    .addEventListener("click", function () {
      callApi("pick_directory").then(function (path) {
        if (path === null) {
          return; // dialog was cancelled
        }
        pendingHomePath = path;
        settingsHomePath.value = path;
      });
    });

  function applyHomeSwitch() {
    /* The last step of "Apply settings and exit" -- the module and
       mastery settings above have already been saved to the
       *current* home by this point (see the handler below), so all
       that's left is the home switch itself, if one was staged via
       "Choose…". With nothing staged, there's nothing left to do but
       close and refresh. Always confirmed, unconditionally, when
       something *is* staged -- unlike refreshMain()'s answerDirty
       gate, switching data directories is a much bigger action (an
       entirely different progress file, possibly different content
       entirely), so it asks first regardless of whether there's a
       draft in progress. */
    if (!pendingHomePath) {
      closeSettingsModal();
      refreshMain();
      return;
    }

    showConfirm(
      "Switch pblearn data directories to \"" +
        pendingHomePath +
        "\"?" +
        (answerDirty ? " Any unsubmitted answer will be discarded." : ""),
      function () {
        callApi("change_home", pendingHomePath).then(function (result) {
          if (result.ok) {
            settingsHomeError.hidden = true;
            pendingHomePath = null;
            settingsHomePath.value = "";
            closeSettingsModal();
            loadQuestion()
              .then(refreshPlan)
              .catch(function () {});
          } else {
            settingsHomeError.textContent = result.error;
            settingsHomeError.hidden = false;
          }
        });
      }
    );
  }

  function refreshModuleDependentPickers() {
    /* Re-fetches the two concept pickers that are otherwise only
       populated once per Settings-modal-open (see openSettingsModal
       below), so a module change made later in the same session
       doesn't leave them showing concepts from the old library. */
    callApi("get_code_handwritten_eligible_counts").then(function (s) {
      codeHandwrittenEligibleCounts = s;
      populateCodeHandwrittenConceptSelect();
      renderCodeHandwrittenList();
    });

    callApi("get_concept_type_counts").then(function (s) {
      conceptTypeCounts = s;
      populateTypeMixConceptSelect();
    });
  }

  function applyModuleSettingsNow(newPaths, newIncludeBundled) {
    /* Saves+reloads immediately, like #treeDirection's own click
       listener does for the Plan pane -- unlike every other Settings
       section, which stays staged until "Apply settings and exit".
       Returns the save's ok flag so a caller that optimistically
       changed its own control (the bundled checkbox) can revert on
       failure. */
    return callApi(
      "save_module_settings",
      newPaths,
      newIncludeBundled
    ).then(function (result) {
      if (!result.ok) {
        moduleSettingsError.textContent = result.error;
        moduleSettingsError.hidden = false;
        return false;
      }

      moduleSettingsError.hidden = true;
      stagedModulePaths = newPaths;
      renderModuleDirList();
      refreshModuleDependentPickers();
      return true;
    });
  }

  document
    .getElementById("addModuleDirBtn")
    .addEventListener("click", function () {
      callApi("pick_directory").then(function (path) {
        if (path === null) {
          return; // dialog was cancelled
        }
        applyModuleSettingsNow(
          stagedModulePaths.concat([path]),
          includeBundledCheckbox.checked
        );
      });
    });

  moduleDirList.addEventListener("click", function (e) {
    var btn = e.target.closest(".remove-module-dir-btn");
    if (!btn) {
      return;
    }

    var newPaths = stagedModulePaths.slice();
    newPaths.splice(Number(btn.dataset.index), 1);
    applyModuleSettingsNow(newPaths, includeBundledCheckbox.checked);
  });

  includeBundledCheckbox.addEventListener("change", function () {
    /* The browser has already flipped .checked by the time this
       runs, so a failed save must flip it back explicitly -- unlike
       the dir-list handlers above, which only ever render
       stagedModulePaths after a successful save and so never need to
       undo an optimistic DOM change. */
    var checked = includeBundledCheckbox.checked;
    applyModuleSettingsNow(stagedModulePaths, checked).then(function (ok) {
      if (!ok) {
        includeBundledCheckbox.checked = !checked;
      }
    });
  });

  practiceModeOptions.forEach(function (opt) {
    opt.addEventListener("click", function () {
      if (practiceModeToggle.dataset.active === opt.dataset.value) {
        return; // already the active mode -- nothing changed
      }

      setPracticeModeActive(opt.dataset.value);
      setPracticeModeSettingsDirty(true);
      updateMasteryOverrideDisabledState();
    });
  });

  function applyPracticeModeSettings() {
    /* Runs first in "Apply settings and exit" below, since Practice
       Mode's own effect on mastery should already be in place before
       applyMasterySettings() reads/saves the (possibly now-moot)
       override field right after it. Resolves true (saved, or
       nothing staged to save) or false (save failed -- the caller
       stops the chain there). */
    if (!practiceModeSettingsDirty) {
      return Promise.resolve(true);
    }

    return callApi(
      "save_practice_mode",
      practiceModeToggle.dataset.active === "practice"
    ).then(function (result) {
      if (result.ok) {
        practiceModeSettingsError.hidden = true;
        setPracticeModeSettingsDirty(false);
        return true;
      }

      practiceModeSettingsError.textContent = result.error;
      practiceModeSettingsError.hidden = false;
      return false;
    });
  }

  masteryOverrideInput.addEventListener("input", function () {
    setMasterySettingsDirty(true);
  });

  requireFullPoolsCheckbox.addEventListener("change", function () {
    setMasterySettingsDirty(true);
  });

  minSimilarityInput.addEventListener("input", function () {
    setMinSimilaritySettingsDirty(true);
  });

  mcRandomizeCheckbox.addEventListener("change", function () {
    setMcRandomizeSettingsDirty(true);
  });

  learnMoreOnWrongCheckbox.addEventListener("change", function () {
    setLearnMoreSettingsDirty(true);
  });

  learnMoreOnRightCheckbox.addEventListener("change", function () {
    setLearnMoreSettingsDirty(true);
  });

  function applyMasterySettings() {
    /* Second step of "Apply settings and exit" below; same
       true/false contract as applyPracticeModeSettings() above. */
    if (!masterySettingsDirty) {
      return Promise.resolve(true);
    }

    /* An empty field means "not set" (None, cleared server-side);
       anything else is parsed as a whole number here so a stray
       decimal is caught before it ever reaches save_mastery_settings
       -- mirroring the CLI's own int()/">= 1" validation in
       cli._mastery_action, since this field isn't restricted to
       whole numbers by the browser alone. */
    var raw = masteryOverrideInput.value.trim();
    var override = null;
    if (raw !== "") {
      if (!/^\d+$/.test(raw) || parseInt(raw, 10) < 1) {
        masterySettingsError.textContent = "N must be a whole number >= 1.";
        masterySettingsError.hidden = false;
        return Promise.resolve(false);
      }
      override = parseInt(raw, 10);
    }

    return callApi(
      "save_mastery_settings",
      override,
      requireFullPoolsCheckbox.checked
    ).then(function (result) {
      if (result.ok) {
        masterySettingsError.hidden = true;
        setMasterySettingsDirty(false);
        return true;
      }

      masterySettingsError.textContent = result.error;
      masterySettingsError.hidden = false;
      return false;
    });
  }

  function applyMcRandomizeSettings() {
    /* New step of "Apply settings and exit" below, between
       applyMasterySettings() and applyCodeSettings(); same
       true/false contract as applyPracticeModeSettings() above. */
    if (!mcRandomizeSettingsDirty) {
      return Promise.resolve(true);
    }

    return callApi(
      "save_mc_randomize",
      mcRandomizeCheckbox.checked
    ).then(function (result) {
      if (result.ok) {
        mcRandomizeSettingsError.hidden = true;
        setMcRandomizeSettingsDirty(false);
        return true;
      }

      mcRandomizeSettingsError.textContent = result.error;
      mcRandomizeSettingsError.hidden = false;
      return false;
    });
  }

  function applyLearnMoreSettings() {
    /* New step of "Apply settings and exit" below, between
       applyMcRandomizeSettings() and applyCodeSettings(); same
       true/false contract as applyPracticeModeSettings() above. */
    if (!learnMoreSettingsDirty) {
      return Promise.resolve(true);
    }

    return callApi(
      "save_learn_more_settings",
      learnMoreOnWrongCheckbox.checked,
      learnMoreOnRightCheckbox.checked
    ).then(function (result) {
      if (result.ok) {
        learnMoreSettingsError.hidden = true;
        setLearnMoreSettingsDirty(false);
        return true;
      }

      learnMoreSettingsError.textContent = result.error;
      learnMoreSettingsError.hidden = false;
      return false;
    });
  }

  function unconfiguredCodeHandwrittenConcepts() {
    /* Every concept get_code_handwritten_eligible_counts() reported
       (with at least one eligible "code" question) that doesn't
       already have a staged code_handwritten entry -- what "Apply to
       all current unconfigured concepts…" actually applies to,
       recomputed fresh each time it's needed rather than cached,
       since the staged list can change while the Settings modal is
       open. */
    return Object.keys(codeHandwrittenEligibleCounts).filter(function (c) {
      return (
        !(c in stagedCodeHandwritten) && codeHandwrittenEligibleCounts[c] > 0
      );
    });
  }

  function updateCodeHandwrittenApplyAllUnconfiguredButtonState() {
    /* Disabled once every current concept with an eligible code
       question already has an entry -- nothing left for the button
       to do, so it shouldn't invite a dead click. */
    var remaining = unconfiguredCodeHandwrittenConcepts();
    codeHandwrittenApplyAllUnconfiguredBtn.disabled = remaining.length === 0;
    codeHandwrittenApplyAllUnconfiguredBtn.title = remaining.length
      ? ""
      : "Every current concept with an eligible code question " +
        "already has a count configured.";
  }

  function renderCodeHandwrittenList() {
    /* Render the staged (unsaved) code_handwritten entries -- one
       goal-row per configured concept, showing its count alongside
       how many eligible questions it actually has (from
       codeHandwrittenEligibleCounts, fetched separately -- see
       openSettingsModal), each removable. */
    var concepts = Object.keys(stagedCodeHandwritten).sort();
    if (!concepts.length) {
      codeHandwrittenList.innerHTML =
        '<p class="plan-empty">No count(s) of concepts requiring ' +
        "handwritten code configured.</p>";
    } else {
      codeHandwrittenList.innerHTML = concepts
        .map(function (concept) {
          var count = stagedCodeHandwritten[concept];
          var eligible = codeHandwrittenEligibleCounts[concept];
          var eligibleNote =
            eligible === undefined ? "" : " (of " + eligible + " eligible)";
          return (
            '<div class="goal-row"><span>' +
            escapeHtml(concept) +
            ": " +
            escapeHtml(String(count)) +
            escapeHtml(eligibleNote) +
            '</span><button class="icon-btn remove-code-handwritten-btn" ' +
            'data-concept="' +
            escapeHtml(concept) +
            '" title="Remove">✕</button></div>'
          );
        })
        .join("");
    }

    updateCodeHandwrittenApplyAllUnconfiguredButtonState();
  }

  codeHandwrittenList.addEventListener("click", function (e) {
    var btn = e.target.closest(".remove-code-handwritten-btn");
    if (!btn) {
      return;
    }

    delete stagedCodeHandwritten[btn.dataset.concept];
    renderCodeHandwrittenList();
    setCodeSettingsDirty(true);
  });

  function populateCodeHandwrittenConceptSelect() {
    /* Every concept with at least one eligible "code" question,
       sorted -- a concept with zero eligible candidates would only
       ever show a "0 eligible" entry if added, so it's left out of
       the picker entirely, same spirit as populateTypeMixConceptSelect
       only listing concepts with at least one provider. */
    var concepts = Object.keys(codeHandwrittenEligibleCounts)
      .filter(function (c) {
        return codeHandwrittenEligibleCounts[c] > 0;
      })
      .sort();
    codeHandwrittenConceptSelect.innerHTML =
      '<option value="">Choose a concept&hellip;</option>' +
      concepts
        .map(function (c) {
          return (
            '<option value="' +
            escapeHtml(c) +
            '">' +
            escapeHtml(c) +
            "</option>"
          );
        })
        .join("");

    updateCodeHandwrittenApplyAllUnconfiguredButtonState();
  }

  function closeCodeHandwrittenEditor() {
    codeHandwrittenEditor.hidden = true;
    codeHandwrittenCountInput.value = "";
    codeHandwrittenEditorLabel.textContent = "";
    codeHandwrittenConceptSelect.value = "";
    codeHandwrittenEditorConcept = null;
  }

  codeHandwrittenAddBtn.addEventListener("click", function () {
    var concept = codeHandwrittenConceptSelect.value;
    if (!concept) {
      return;
    }

    codeHandwrittenEditorConcept = concept;
    codeHandwrittenEditorLabel.textContent = "Editing: " + concept;
    codeHandwrittenCountInput.value =
      concept in stagedCodeHandwritten ? stagedCodeHandwritten[concept] : "";
    codeHandwrittenEditor.hidden = false;
  });

  codeHandwrittenApplyAllUnconfiguredBtn.addEventListener(
    "click",
    function () {
      var unconfigured = unconfiguredCodeHandwrittenConcepts();
      if (!unconfigured.length) {
        codeSettingsError.textContent =
          "Every current concept with an eligible code question " +
          "already has a count configured.";
        codeSettingsError.hidden = false;
        return;
      }

      codeHandwrittenEditorConcept = "__all_unconfigured__";
      codeHandwrittenEditorLabel.textContent =
        "Editing: all " +
        unconfigured.length +
        " current unconfigured concept(s)";
      codeHandwrittenCountInput.value = "";
      codeSettingsError.hidden = true;
      codeHandwrittenEditor.hidden = false;
    }
  );

  codeHandwrittenCancelRowBtn.addEventListener("click", function () {
    closeCodeHandwrittenEditor();
  });

  codeHandwrittenSaveRowBtn.addEventListener("click", function () {
    if (!codeHandwrittenEditorConcept) {
      return;
    }

    /* "all" (case-insensitive) or a non-negative integer, mirroring
       the CLI's own _parse_code_handwritten_count. */
    var raw = codeHandwrittenCountInput.value.trim();
    var count;
    if (raw.toLowerCase() === "all") {
      count = "all";
    } else if (/^\d+$/.test(raw)) {
      count = parseInt(raw, 10);
    } else {
      codeSettingsError.textContent =
        "Count must be a non-negative whole number or \"all\".";
      codeSettingsError.hidden = false;
      return;
    }

    codeSettingsError.hidden = true;

    if (codeHandwrittenEditorConcept === "__all_unconfigured__") {
      /* Recompute fresh rather than trusting whatever was
         unconfigured when the editor opened, same as type_mix's own
         "all-unconfigured" save does. */
      unconfiguredCodeHandwrittenConcepts().forEach(function (concept) {
        stagedCodeHandwritten[concept] = count;
      });
    } else {
      stagedCodeHandwritten[codeHandwrittenEditorConcept] = count;
    }

    renderCodeHandwrittenList();
    closeCodeHandwrittenEditor();
    setCodeSettingsDirty(true);
  });

  function showCodeHandwrittenShortfallsIfAny(shortfalls) {
    /* Shared by both branches of applyCodeSettings() below -- a
       fresh save's response and a cached, still-standing shortfall
       from a previous session. The save itself (or simply not
       touching the section) still succeeded either way; there's
       nothing to confirm/cancel about a shortfall, so showInfo (not
       showConfirm) is the right dialog here. */
    var concepts = Object.keys(shortfalls).sort();
    if (!concepts.length) {
      return;
    }

    var lines = concepts.map(function (concept) {
      var s = shortfalls[concept];
      return (
        concept +
        ": requested " +
        s.requested +
        ", only " +
        s.available +
        " available"
      );
    });
    showInfo(
      "Some concepts couldn't fully apply their configured " +
        "count of questions requiring handwritten code " +
        "(questions that teach more than one concept are " +
        "excluded):\n\n" +
        lines.join("\n") +
        "\n\nPlease return to Settings and correct the count(s) " +
        "as needed."
    );
  }

  function applyCodeSettings() {
    /* Third step of "Apply settings and exit" below; same true/false
       contract as applyPracticeModeSettings()/applyMasterySettings()
       above. save_code_handwritten_settings replaces the whole
       setting with stagedCodeHandwritten, so a concept removed from
       the staged list is correctly cleared.

       A shortfall is a standing problem, not a one-time save-time
       notice -- if the section wasn't touched this session (nothing
       to save), codeHandwrittenShortfalls still holds whatever the
       Settings modal fetched on open, so a shortfall from an earlier
       session keeps being reported on every Apply until the count or
       the eligible questions actually change, rather than being
       hidden the moment its first dialog is dismissed. */
    if (!codeSettingsDirty) {
      showCodeHandwrittenShortfallsIfAny(codeHandwrittenShortfalls);
      return Promise.resolve(true);
    }

    return callApi(
      "save_code_handwritten_settings",
      stagedCodeHandwritten
    ).then(function (result) {
      if (!result.ok) {
        codeSettingsError.textContent = result.error;
        codeSettingsError.hidden = false;
        return false;
      }

      codeSettingsError.hidden = true;
      setCodeSettingsDirty(false);

      codeHandwrittenShortfalls = result.shortfalls || {};
      showCodeHandwrittenShortfallsIfAny(codeHandwrittenShortfalls);

      return true;
    });
  }

  function applyMinSimilaritySettings() {
    /* Fourth step of "Apply settings and exit" below, between
       applyCodeSettings() and applyTypeMixSettings(); same
       true/false contract as applyMasterySettings() above. Always a
       whole number 0-100 (the browser's own min/max/step on the
       input already constrain it, but mirrored here the same way
       applyMasterySettings() mirrors cli._mastery_action's own
       validation, since nothing stops a value outside that range
       reaching this code some other way). */
    if (!minSimilaritySettingsDirty) {
      return Promise.resolve(true);
    }

    var raw = minSimilarityInput.value.trim();
    if (!/^\d+$/.test(raw) || parseInt(raw, 10) > 100) {
      minSimilaritySettingsError.textContent =
        "N must be a whole number from 0 to 100.";
      minSimilaritySettingsError.hidden = false;
      return Promise.resolve(false);
    }

    return callApi(
      "save_handwritten_similarity_settings",
      parseInt(raw, 10)
    ).then(function (result) {
      if (result.ok) {
        minSimilaritySettingsError.hidden = true;
        setMinSimilaritySettingsDirty(false);
        return true;
      }

      minSimilaritySettingsError.textContent = result.error;
      minSimilaritySettingsError.hidden = false;
      return false;
    });
  }

  function unconfiguredConcepts() {
    /* Every concept get_concept_type_counts() reported that doesn't
       already have a staged type_mix entry -- what "Apply to all
       current unconfigured concepts…" actually applies to, recomputed
       fresh each time it's needed rather than cached, since the
       staged list can change while the Settings modal is open. */
    return Object.keys(conceptTypeCounts).filter(function (c) {
      return !(c in stagedTypeMix);
    });
  }

  function updateApplyAllUnconfiguredButtonState() {
    /* Disabled once every current concept already has an entry --
       nothing left for the button to do, so it shouldn't invite a
       dead click. */
    var remaining = unconfiguredConcepts();
    typeMixApplyAllUnconfiguredBtn.disabled = remaining.length === 0;
    typeMixApplyAllUnconfiguredBtn.title = remaining.length
      ? ""
      : "Every current concept already has a type mix configured.";
  }

  function renderTypeMixList() {
    /* Render the staged (unsaved) type_mix entries -- one goal-row
       per configured concept, summarized as "concept: type=weight,
       ...", each removable, mirroring renderModuleDirList()'s shape.
       Nothing here distinguishes a bulk-applied entry from one added
       one at a time -- once staged, they're the same kind of entry. */
    var concepts = Object.keys(stagedTypeMix).sort();
    if (!concepts.length) {
      typeMixList.innerHTML =
        '<p class="plan-empty">No type mix configured.</p>';
    } else {
      typeMixList.innerHTML = concepts
        .map(function (concept) {
          var weights = stagedTypeMix[concept];
          var summary = Object.keys(weights)
            .map(function (t) {
              return t + "=" + weights[t];
            })
            .join(", ");
          return (
            '<div class="goal-row"><span>' +
            escapeHtml(concept) +
            ": " +
            escapeHtml(summary) +
            '</span><button class="icon-btn remove-type-mix-btn" ' +
            'data-concept="' +
            escapeHtml(concept) +
            '" title="Remove">✕</button></div>'
          );
        })
        .join("");
    }

    updateApplyAllUnconfiguredButtonState();
  }

  typeMixList.addEventListener("click", function (e) {
    var btn = e.target.closest(".remove-type-mix-btn");
    if (!btn) {
      return;
    }

    delete stagedTypeMix[btn.dataset.concept];
    renderTypeMixList();
    setTypeMixSettingsDirty(true);
  });

  function populateTypeMixConceptSelect() {
    /* Every concept with at least one provider, sorted -- the same
       source get_concept_type_counts() reads (lib.concepts), so a
       concept with zero questions never appears here to begin with. */
    var concepts = Object.keys(conceptTypeCounts).sort();
    typeMixConceptSelect.innerHTML =
      '<option value="">Choose a concept&hellip;</option>' +
      concepts
        .map(function (c) {
          return (
            '<option value="' +
            escapeHtml(c) +
            '">' +
            escapeHtml(c) +
            "</option>"
          );
        })
        .join("");

    updateApplyAllUnconfiguredButtonState();
  }

  function closeTypeMixEditor() {
    typeMixEditor.hidden = true;
    typeMixEditorRows.innerHTML = "";
    typeMixEditorLabel.textContent = "";
    typeMixConceptSelect.value = "";
    typeMixEditorMode = null;
  }

  function renderTypeMixWeightRow(type, label, current) {
    /* One labeled weight input, shared by both editor flows below --
       they differ only in how the label/current value are computed,
       not in the input markup itself. */
    return (
      '<label class="settings-checkbox">' +
      escapeHtml(label) +
      ':<input type="number" min="0" step="any" ' +
      'class="type-mix-weight-input" data-type="' +
      escapeHtml(type) +
      '" value="' +
      escapeHtml(current === undefined ? "" : String(current)) +
      '" placeholder="not used"></label>'
    );
  }

  function openTypeMixEditor(concept) {
    /* One labeled number input per type this concept actually has
       providers of (from conceptTypeCounts), pre-filled with the
       concept's already-staged weight for that type, if any --
       re-adding an already-configured concept edits it in place. */
    var counts = conceptTypeCounts[concept] || {};
    var existing = stagedTypeMix[concept] || {};

    typeMixEditorMode = { kind: "concept", concept: concept };
    typeMixEditorLabel.textContent = "Editing: " + concept;
    typeMixEditorRows.innerHTML = Object.keys(counts)
      .sort()
      .map(function (t) {
        return renderTypeMixWeightRow(
          t,
          t + " (" + counts[t] + " available)",
          existing[t]
        );
      })
      .join("");

    typeMixEditor.hidden = false;
  }

  function openTypeMixEditorForAllUnconfigured() {
    /* One labeled weight input per type that appears in *any*
       currently-unconfigured concept, labeled with an aggregate count
       across just those concepts -- there's no single concept's
       content to scope the rows to here, unlike openTypeMixEditor()
       above. Saving applies the same weights to every one of them
       (see typeMixSaveRowBtn's handler), recomputed fresh at save
       time in case the staged list changed while this was open. */
    var unconfigured = unconfiguredConcepts();
    if (!unconfigured.length) {
      typeMixSettingsError.textContent =
        "Every current concept already has a type mix configured.";
      typeMixSettingsError.hidden = false;
      return;
    }

    var aggregate = {}; // type -> {count, concepts}
    unconfigured.forEach(function (c) {
      var counts = conceptTypeCounts[c] || {};
      Object.keys(counts).forEach(function (t) {
        if (!aggregate[t]) {
          aggregate[t] = { count: 0, concepts: 0 };
        }
        aggregate[t].count += counts[t];
        aggregate[t].concepts += 1;
      });
    });

    typeMixEditorMode = { kind: "all-unconfigured" };
    typeMixEditorLabel.textContent =
      "Editing: all " +
      unconfigured.length +
      " current unconfigured concept(s)";
    typeMixEditorRows.innerHTML = Object.keys(aggregate)
      .sort()
      .map(function (t) {
        var info = aggregate[t];
        return renderTypeMixWeightRow(
          t,
          t +
            " (" +
            info.count +
            " available across " +
            info.concepts +
            " concept(s))",
          undefined
        );
      })
      .join("");

    typeMixSettingsError.hidden = true;
    typeMixEditor.hidden = false;
  }

  typeMixAddBtn.addEventListener("click", function () {
    var concept = typeMixConceptSelect.value;
    if (!concept) {
      return;
    }

    openTypeMixEditor(concept);
  });

  typeMixApplyAllUnconfiguredBtn.addEventListener("click", function () {
    openTypeMixEditorForAllUnconfigured();
  });

  typeMixCancelRowBtn.addEventListener("click", function () {
    closeTypeMixEditor();
  });

  typeMixSaveRowBtn.addEventListener("click", function () {
    if (!typeMixEditorMode) {
      return;
    }

    /* An empty field means "not used for this type," matching
       masteryOverrideInput's own blank-means-unset convention --
       only fields with an actual positive number become part of the
       staged weights. */
    var weights = {};
    var inputs = typeMixEditorRows.querySelectorAll(
      ".type-mix-weight-input"
    );
    for (var i = 0; i < inputs.length; i++) {
      var raw = inputs[i].value.trim();
      if (raw === "") {
        continue;
      }

      var weight = parseFloat(raw);
      if (!(weight > 0)) {
        typeMixSettingsError.textContent =
          "Each weight must be a positive number.";
        typeMixSettingsError.hidden = false;
        return;
      }

      weights[inputs[i].dataset.type] = weight;
    }

    if (!Object.keys(weights).length) {
      typeMixSettingsError.textContent =
        "Enter at least one type's weight.";
      typeMixSettingsError.hidden = false;
      return;
    }

    typeMixSettingsError.hidden = true;

    if (typeMixEditorMode.kind === "concept") {
      stagedTypeMix[typeMixEditorMode.concept] = weights;
    } else {
      /* "all-unconfigured" -- recompute fresh rather than trusting
         whatever was unconfigured when the editor opened, and clone
         the weights object per concept so editing one concept later
         doesn't alias another's through a shared reference. */
      unconfiguredConcepts().forEach(function (concept) {
        var clone = {};
        Object.keys(weights).forEach(function (t) {
          clone[t] = weights[t];
        });
        stagedTypeMix[concept] = clone;
      });
    }

    renderTypeMixList();
    closeTypeMixEditor();
    setTypeMixSettingsDirty(true);
  });

  function applyTypeMixSettings() {
    /* Fourth step of "Apply settings and exit" below; same
       true/false contract as applyCodeSettings() above.
       save_type_mix_settings replaces the whole setting with
       stagedTypeMix, so a concept removed from the staged list is
       correctly cleared, not left behind. */
    if (!typeMixSettingsDirty) {
      return Promise.resolve(true);
    }

    return callApi("save_type_mix_settings", stagedTypeMix).then(function (
      result
    ) {
      if (result.ok) {
        typeMixSettingsError.hidden = true;
        setTypeMixSettingsDirty(false);
        return true;
      }

      typeMixSettingsError.textContent = result.error;
      typeMixSettingsError.hidden = false;
      return false;
    });
  }

  document
    .getElementById("settingsApplyBtn")
    .addEventListener("click", function () {
      /* Sequential, not parallel -- each step only makes sense
         against the still-current home, and a later step should
         never run if an earlier one failed, since its own error is
         still showing and needs fixing first. The home switch (if
         any) always runs last, since it's the most impactful step
         and everything else should already be safely saved to the
         *current* home before leaving it. Module settings aren't
         part of this chain at all -- they're saved immediately when
         changed (see applyModuleSettingsNow() above), not staged. */
      applyPracticeModeSettings().then(function (practiceModeOk) {
        if (!practiceModeOk) {
          return;
        }

        applyMasterySettings().then(function (masteryOk) {
          if (!masteryOk) {
            return;
          }

          applyMcRandomizeSettings().then(function (mcRandomizeOk) {
            if (!mcRandomizeOk) {
              return;
            }

            applyLearnMoreSettings().then(function (learnMoreOk) {
              if (!learnMoreOk) {
                return;
              }

              applyCodeSettings().then(function (codeOk) {
                if (!codeOk) {
                  return;
                }

                applyMinSimilaritySettings().then(function (
                  minSimilarityOk
                ) {
                  if (!minSimilarityOk) {
                    return;
                  }

                  applyTypeMixSettings().then(function (typeMixOk) {
                    if (!typeMixOk) {
                      return;
                    }

                    applyHomeSwitch();
                  });
                });
              });
            });
          });
        });
      });
    });

  // ---- exit ----

  document.getElementById("exitBtn").addEventListener("click", function () {
    /* Confirms here, in JS, rather than leaving it to
       window.events.closing's own native-dialog confirm (still the
       native close button's only path) -- that handler's
       create_confirmation_dialog() call is only actually safe on
       Windows (a real nested message-loop modal); on macOS (Cocoa)
       and Linux (GTK), confirmed directly from pywebview's own
       installed source, it schedules the dialog onto the same
       thread it then blocks waiting for, which can never run it --
       a genuine deadlock (the Mac "spinning pinwheel," forcing a
       Force Quit), not a hypothetical one. See
       wiki/architecture/gui.md's "Exit confirmation" section for the
       full before/after. This button can ask safely instead, since
       answerDirty/each settings flag are already tracked
       client-side -- no native dialog, no cross-thread call,
       nothing to deadlock against. */
    function doExit() {
      callApi("exit_app").catch(function () {}); // already shown via callApi's banner
    }

    if (answerDirty || anySettingsDirty()) {
      showConfirm(
        "Exit pblearn? You have an unsubmitted answer or unsaved " +
          "settings that will be lost if you exit.",
        doExit
      );
    } else {
      doExit();
    }
  });

  // ---- open a locked clone (ordinary homes only) ----

  document
    .getElementById("openCloneBtn")
    .addEventListener("click", function () {
      /* Picks a clone directory, confirms, then switches this
         session's backend state into "pending clone" via
         Api.open_clone and re-runs init() -- the same
         get_lock_state()-driven startup check that shows the
         password gate for a CLI-launched `--home <clone> gui`
         session, just invoked directly instead of via a fresh page
         load. A real `window.location.reload()` was tried first and
         looked right when testing unfrozen, but didn't reliably
         re-fire pywebviewready in a packaged build -- the backend
         switched into locked-clone state correctly either way (confirmed:
         Settings' own restricted-clone banner showed), but the
         frontend was left exactly as it was before, with no lock
         gate ever shown and calls like get_concept_type_counts()
         then failing with LockedError the moment anything touched
         the now-locked backend. Calling init() directly, in the same
         page/JS context, sidesteps that reload-reliability question
         entirely -- the same reasoning change_home's own success
         handler already uses (it never reloads either). Hiding every
         modal-overlay first is defensive: none should legitimately
         be open here (a modal-overlay's own z-index already sits
         above the rail, so one being open should mean this button
         isn't even clickable), but a stale one visibly left open
         over a freshly-opened clone would be confusing regardless of
         how it got there. No per-feature error element of its own
         (unlike Settings/Verify's modals) -- this isn't a modal, so a
         failed attempt just uses the global error banner. */
      callApi("pick_directory").then(function (path) {
        if (path === null) {
          return; // dialog was cancelled
        }

        showConfirm(
          'Open the locked clone at "' +
            path +
            '"?' +
            (answerDirty
              ? " Any unsubmitted answer will be discarded."
              : ""),
          function () {
            callApi("open_clone", path).then(function (result) {
              if (result.ok) {
                document
                  .querySelectorAll(".modal-overlay")
                  .forEach(function (overlay) {
                    overlay.hidden = true;
                  });
                init();
              } else {
                showError(result.error);
              }
            });
          }
        );
      });
    });

  // ---- lock gate (password-locked clones) ----

  var appRoot = document.querySelector(".app");
  var lockGate = document.getElementById("lockGate");
  var lockPassword = document.getElementById("lockPassword");
  var lockError = document.getElementById("lockError");

  function applyCloneRestrictions(isClone, certificateEnabled) {
    /* Cosmetic only -- the real boundary is already server-side in
       Api's guards; this just keeps a locked clone's UI from
       offering actions that are refused anyway. Covers every one of
       Api's guarded methods: goal add/remove and pool edits live
       inside the plan modal, so hiding its one entry point
       (changePlan) covers all of them without hiding each
       individually; new/save-plan live in the same modal and are
       covered the same way; module settings, mastery/pool settings,
       the data-directory switch, and the "Mint"/"Open Clone" rail
       buttons (each its own entry point, like Settings) are each
       hidden directly. #changePlanDivider is hidden alongside
       changePlan itself -- it exists only to separate that one
       between-plan action from the within-plan ones to its right
       (see wiki/decisions/plan-pane-concept-focus.md's Proposal-E
       Follow-on), so it has nothing left to separate once changePlan
       itself is gone; confirmed directly (a real user opening a real
       minted clone) that hiding changePlan alone left a stray,
       now-meaningless line floating at the row's own left edge. */
    document.getElementById("changePlan").hidden = isClone;
    document.getElementById("changePlanDivider").hidden = isClone;
    document.getElementById("mintBtn").hidden = isClone;
    document.getElementById("openCloneBtn").hidden = isClone;

    var moduleSearchSection = document.getElementById("moduleSearchSection");
    if (moduleSearchSection) {
      moduleSearchSection.hidden = isClone;
    }

    var practiceModeSection = document.getElementById("practiceModeSection");
    if (practiceModeSection) {
      practiceModeSection.hidden = isClone;
    }

    var masterySettingsSection = document.getElementById(
      "masterySettingsSection"
    );
    if (masterySettingsSection) {
      masterySettingsSection.hidden = isClone;
    }

    var mcRandomizeSettingsSection = document.getElementById(
      "mcRandomizeSettingsSection"
    );
    if (mcRandomizeSettingsSection) {
      mcRandomizeSettingsSection.hidden = isClone;
    }

    var learnMoreSettingsSection = document.getElementById(
      "learnMoreSettingsSection"
    );
    if (learnMoreSettingsSection) {
      learnMoreSettingsSection.hidden = isClone;
    }

    var codeSettingsSection = document.getElementById("codeSettingsSection");
    if (codeSettingsSection) {
      codeSettingsSection.hidden = isClone;
    }

    var typeMixSettingsSection = document.getElementById(
      "typeMixSettingsSection"
    );
    if (typeMixSettingsSection) {
      typeMixSettingsSection.hidden = isClone;
    }

    var dataDirectoryActions = document.getElementById(
      "dataDirectoryActions"
    );
    if (dataDirectoryActions) {
      dataDirectoryActions.hidden = isClone;
    }

    var settingsLockedNote = document.getElementById("settingsLockedNote");
    if (settingsLockedNote) {
      settingsLockedNote.hidden = !isClone;
    }

    // Not a restriction -- the one rail item a clone *reveals* rather
    // than hides, since generating a certificate only makes sense
    // for a clone at all. Also hidden when certificateEnabled is
    // false (a --no-password clone, whose shared signing key can't
    // prove anything about one specific student), same as isClone
    // being false -- certificateEnabled is meaningless on its own
    // for an ordinary home, where isClone already forces this
    // hidden regardless of what's passed for it.
    document.getElementById("certificateBtn").hidden =
      !isClone || !certificateEnabled;
  }

  document.getElementById("lockForm").addEventListener("submit", function (e) {
    e.preventDefault();
    lockError.hidden = true;

    withBusyCursor(window.pywebview.api.unlock(lockPassword.value))
      .then(function (result) {
        if (!result.ok) {
          lockError.textContent = result.error || "Incorrect password.";
          lockError.hidden = false;
          return;
        }
        lockGate.hidden = true;
        appRoot.hidden = false;
        init();
      })
      .catch(function (err) {
        lockError.textContent = describeError(err);
        lockError.hidden = false;
      });
  });

  // ---- startup ----

  function init() {
    /* window.pywebview isn't ready at page load -- it's injected in
       a background thread after the page's own load event -- so
       nothing calls the API before this fires. First check whether
       this is a locked clone still awaiting its password: if so,
       show the lock gate instead of loading a question, which would
       fail -- there's no Store/Library to load one from yet.
       Question first, then plan, so the plan's initial render
       already knows the current question to highlight. */
    callApi("get_lock_state").then(function (state) {
      applyCloneRestrictions(state.is_clone, state.certificate_enabled);

      if (state.is_clone && !state.authenticated) {
        if (state.no_password) {
          /* A --no-password clone: never show the lock screen at
             all -- just unlock with the same fixed empty password
             the bundle was minted with (mint.py's own
             mint_clones()), then fall through to the normal
             loadQuestion()/refreshPlan() startup below exactly as
             if this had been an ordinary home all along.

             callApi, not a raw window.pywebview.api.unlock() call,
             specifically so an unexpected rejection (an uncaught
             Python-side exception -- confirmed directly: a real
             packaged build's missing `cryptography` dependency hit
             exactly this, surfacing as a silently-abandoned promise
             with no error shown at all and the student just staring
             at an empty "no goals" screen) still shows something in
             the error banner, instead of failing invisibly. */
          callApi("unlock", "")
            .then(function (result) {
              if (!result.ok) {
                showError(
                  "Failed to open this clone: " +
                    (result.error || "unknown error")
                );
                return;
              }
              return loadQuestion().then(refreshPlan);
            })
            .catch(function () {}); // already shown via callApi's banner
          return;
        }

        appRoot.hidden = true;
        lockGate.hidden = false;
        lockPassword.focus();
        return;
      }

      loadQuestion()
        .then(refreshPlan)
        .catch(function () {}); // already shown via callApi's banner
    });
  }

  window.addEventListener("pywebviewready", init);
})();
