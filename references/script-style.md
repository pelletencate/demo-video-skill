# Script style: what a first draft gets wrong

Each pair below is a draft that sounded fine to the author and the same text after the narrator rewrote it to say it
their way. The drafts were written for a text-to-speech voice; a person reading them out loud changed the same things
in nearly every scene. Write the first draft the way the right-hand side reads. The examples use a made-up fulfilment
report so they carry over to any app.

## Announce the topic, then say what it gives the viewer

Don't open with a rhetorical question, and don't narrate the video's own frame (its audience, what it "covers").

- Draft: "Which orders shipped late, which are stuck, and what did each cost us? That is the question the Fulfilment report answers. This walkthrough is for our support team, so it covers how the report behaves, how it's switched on, and what to tell a customer."
- Say: "Let's talk about the new Fulfilment report. It shows which orders shipped late, which are stuck, and what each one cost you. It's behind the fulfilment flag, and available to everyone with the Reports permission."

## Every scene opens with a sentence that says what the scene is about

The draft jumped straight into the mechanics. A signpost sentence tells the viewer where they are before anything moves.

- Draft: "Group by gathers rows under a line with each column's subtotal. The choices are carrier, warehouse, status."
- Say: "You can also group the report. Click "Group by" to pick a grouping type. The rows then show in collapsible groups, with their own totals."

Other openers that worked: "Let's talk about presets.", "You can export the entire report to Excel.", "Another way to open the report is the new timeline view."

## Describe what it does, not how it works inside

Cut thresholds, caching rules, formulas and rationale that the viewer can't act on. Keep the behaviour.

- Draft: "A copy counts as fresh for thirty times as long as it took to build, at least fifteen minutes and at most twelve hours."
- Say: "The colour change is time-based, and doesn't necessarily mean there's new data."
- Draft: "The search box matches the start of any word in the text columns on screen."
- Say: "The search box searches anything you can see on screen."
- Draft: "The row count sits above the sheet, with page arrows once there are more than a hundred rows."
- Say: "The number of items sits above the sheet."
- Cut outright: "…which makes big reports much faster to build", "Nothing is shared, so a colleague opening the same report builds theirs", "laid out like the timeline's".

## Explain why in a clause, where the draft only asserted

The narrator added the reason, or the cause of a result that would otherwise look like a bug.

- Draft: "Add Express, and nothing matches."
- Say: "This order went out by standard shipping, so if I filter by Express, nothing matches, and the report says which filters are in the way."
- Draft: "Clearing takes Shipped off as well, so it asks to regenerate once more."
- Say: "If you clear the filters, it asks to regenerate once more, because you took off the "Shipped only" filter."
- Draft: "Each user gets their own copy."
- Say: "…it is cached in that user's account, so changing it will be considerably faster."

This is why the rewritten script ran about 12% longer than the draft (1,208 words against 1,081) even though internals were cut: the plain-language reasons outweighed them.

## Say "Let's" for what you do, "You can" for what is possible

Bare imperatives sound like a manual read aloud. The demonstrator talks as someone doing it with the viewer.

- Draft: "Untick Weight. Tick Carrier, and Warehouse."
- Say: "Let's remove Weight, and add Carrier, and Warehouse."
- Draft: "Take Carrier."
- Say: "Let's group by Carrier."
- Draft: "New columns land at the end. Drag a header to move it."
- Say: "When you add a column, it gets added all the way on the right. You can reorder the columns just by dragging them across."

## Say what kind of thing it is, and where to look

Name the control by its type and its label: "the Filters button", not "Filters"; 'the link that says "what's new"', not "what's new". A bare label could be a heading, a tab or a word in the text. Saying the kind (button, link, tab, menu, checkbox, field, column header) tells the viewer what to look for and what the pointer is about to do. Say where when it isn't obvious.

- Draft: "Filters opens the sidebar."
- Say: "The "Filters" button opens the sidebar."
- Draft: "Columns opens the full list."
- Say: "The "Columns" button opens the full list of available columns."
- Draft: "Open What's new."
- Say: "Click the link that says "What's new"."
- Draft: "Top right, this button shows how old the data is. Hover it for the exact time."
- Say: "Look at the top right: this button shows how old the data is."
- Quote the on-screen label: the "Filters" button, "Group by", "Generate report", "undo", "Collapse all". Leave out actions the scene doesn't need to show (the hover for an exact time was dropped).

## Numbers: digits for a person, words for the speech synthesizer

Spell numbers, dates and abbreviations out only for a generated voice, which reads digits unreliably. A narrator reading digits says them naturally, and the aligner handles it.

- Draft: "forty-one percent", "eighty-seven and a half percent".
- Say: "41%", "87.5 percent", "10 seconds".

## Say the label where the action happens

Each step of a scene (a beat) waits for one word of the narration, placed after the script exists. The words that make the best anchors are the ones the viewer can see at that moment: an on-screen label ("Regenerate", "Standard"), a name from the data ("Rotterdam"), or the verb when the action is the point ("Click"). Descriptive filler ("the old rows", "hover over it") makes a weak anchor, and a rewrite tends to remove it. So put each step's label in the sentence that describes it, in the order the steps happen, with a beat of speech between two steps that each need a second or two on screen.
