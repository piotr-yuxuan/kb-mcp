---
name: open-questions
description: Puts to the owner of this project the questions of four-loops that wait for them, one at a time, in Claude's dialog of choices, where four-loops shows the words of each question and keeps what they pick. Use when the owner asks what waits for them, wants to answer the open questions, or changes an answer.
---

# Open questions

The owner reads one small case at a time and picks what should happen. The answers are theirs: you open the dialogs, and
choose nothing.

1. **See what waits**: run `four-loops question show` in the project's folder. If nothing does, say so and stop. Take the
   questions in the order in which it prints them, unless the owner names one. Do not retell them, and do not say which
   ending you would choose, not even that there is a recommendation.

2. **Put one question**: call `AskUserQuestion` with a single question, whose text is the id alone, such as
   `run-ends-once`, and nothing else in the call:

   ```json
   {"questions": [{"question": "run-ends-once", "header": "Question", "multiSelect": false, "options": [
     {"label": "four-loops did not put this question", "description": "Its hook does not run here: nothing that you choose is kept"},
     {"label": "Leave it open", "description": "Nothing changes"}]}]}
   ```

   The hook of four-loops puts the case and its endings in the place of these words.

3. **Read what comes back.** An answer is kept only where four-loops says so beside the reply. Then put the next question.
   - Beside a reply in the owner's own words, four-loops says how to record them. Do so if they settle the question; if the
     owner asks something, answer them, then put the question again.
   - `Not now` leaves the question as it is: go on to the next.
   - If the owner closes the dialog, stop there: the others wait.
   - If nothing is said beside an ending that they picked, nothing was kept: say so, and put the question again, once.
     If nothing is said the second time either, stop, and give them the command for a terminal, as below.
   - If they picked one of your two options, the hook does not run in this session. Stop, and give them the command that
     `four-loops question show` prints under each question, which they run at a terminal.

4. **End with one message**, since the notices of four-loops may be folded out of sight: for each question that they answered,
   what they chose, what was recommended and why, and what follows; then those that still wait. Begin nothing of what follows
   unless they ask. To change an answer, they say so, and you put the question again.
