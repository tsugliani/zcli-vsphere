"""The build book's content, kept as data so gallery.py can render it."""

from testcount import counts as _test_counts

# Every issue found during the build, with diagnosis and the reasoning behind the fix.
ISSUES = [
 dict(n=1, area="Textual", title="A method name silently hijacked the framework",
   symptom="Mounting the environment manager crashed with <code>IndexError: pop from empty list</code>, "
           "thrown from deep inside Textual's widget registration — nowhere near my code.",
   cause="I had named a helper <code>_attach</code>. Textual calls <code>Widget._attach(parent)</code> "
         "during registration, so mounting the screen invoked my method, which tried to switch screens "
         "before any screen existed.",
   fix="Renamed to <code>use_session</code>. Then, rather than trust that I would not do it again, I swept "
       "every screen class for names Textual already owns and found <code>_add_children</code> on the "
       "explorer — the same trap, unexploded. <code>tests/test_tui_contract.py</code> now fails if any "
       "screen defines a framework-owned name.",
   why="One instance is a typo; a class of bug is a design gap. The sweep cost a minute and found a second "
       "landmine that would have detonated later, in a different screen, looking like a different bug.",
   tag="latent"),

 dict(n=2, area="Rich / Textual", title="Style names meant nothing to the TUI",
   symptom="<code>rich.errors.MissingStyle: Failed to get style 'ok'</code> as soon as the explorer "
           "rendered a coloured cell.",
   cause="Column descriptors return style <em>names</em> (<code>ok</code>, <code>warn</code>), which Rich "
         "resolves through a <code>Theme</code>. The CLI console has that theme; Textual's console does not.",
   fix="Added <code>theme.hexed(name)</code> mapping every name to its literal hex, used wherever Rich's "
       "theme is unavailable.",
   why="The alternative — duplicating the palette in the TUI — would let the two surfaces drift apart, "
       "which is exactly what the shared descriptor table exists to prevent.",
   tag="design"),

 dict(n=3, area="pyvmomi", title="A property path valid on one vCenter is rejected on another",
   symptom="<code>cluster list</code> died with an <code>AttributeError</code> about "
           "<code>__typer_developer_exception__</code> — a message with no relationship to the cause.",
   cause="Two problems stacked. <code>summary.currentEVCModeKey</code> is not an addressable property path "
         "on 8.0.3, so the collector raised <code>InvalidProperty</code>; and pyvmomi faults are "
         "<code>VmomiSupport</code> objects rather than ordinary exceptions, so Typer's error handler broke "
         "trying to tag one, hiding the real fault.",
   fix="Collect <code>summary</code> as a whole object and read attributes locally, and convert any pyvmomi "
       "fault to our own error type at the CLI boundary.",
   why="Reading the whole summary is still one round trip, and it is immune to per-version path differences. "
       "The boundary conversion matters more: without it every future vSphere fault would surface as the "
       "same meaningless Typer error.",
   tag="correctness"),

 dict(n=4, area="Resolver", title="A VM named <code>zbox-01</code> was mistaken for a moref",
   symptom="<code>vm info zbox-01</code> reported <em>no object with moref zbox-01</em>.",
   cause="My moref pattern was <code>[a-z]+-[a-z]?\\d+</code>, which also matches ordinary VM names. "
         "Anything named <em>word-digits</em> was routed to moref lookup and failed.",
   fix="Restricted the pattern to vSphere's actual type prefixes (<code>vm-</code>, <code>host-</code>, "
       "<code>domain-c</code>, <code>resgroup-v</code>, …), and made a moref-shaped miss fall through to "
       "name matching rather than erroring.",
   why="Caught by a unit test written before any real lookup — the sort of bug that would otherwise have "
       "appeared on the user's very first command against their own naming convention.",
   tag="caught-by-test"),

 dict(n=5, area="HttpNfcLease", title="The 403 was not an authentication problem",
   symptom="Every OVA upload failed with <code>HTTP 403 Forbidden</code>. I added the session cookie. Still "
           "403. Two attempts spent on the wrong hypothesis.",
   cause="Printing the response <em>body</em> revealed <code>File exists, but overwrite was not requested</code>. "
         "<code>ImportVApp</code> pre-creates the target file, so a plain PUT is refused. The fix is an "
         "<code>Overwrite: t</code> header, with <code>fileItem.create</code> choosing POST versus PUT.",
   fix="Send the header, pick the verb from <code>create</code>, and — the lasting change — include the "
       "response body in the error text.",
   why="A status code alone sent me down a blind alley twice. The body said exactly what was wrong. Any "
       "error that quotes an HTTP status now quotes the body with it.",
   tag="diagnosis"),

 dict(n=6, area="OVF", title="There is no such thing as a required OVF property",
   symptom="Deploying zbox refused: <em>required properties have no value: guestinfo.sshkey</em>. An unset "
           "SSH key is not an error.",
   cause="I had assumed OVF distinguishes required from optional. It does not — a descriptor only says "
         "<code>userConfigurable</code>. So my check treated every unset configurable property as fatal.",
   fix="Empty configurable properties are now <em>named and sent as <code>\"\"</code></em>, with "
       "<code>--strict-props</code> to refuse instead.",
   why="The spec's intent was 'do not silently send an empty string for something that matters'. Naming them "
       "achieves that; refusing makes the command unusable for genuinely optional values. The descriptor "
       "cannot tell us which is which, so the operator decides.",
   tag="spec-was-wrong"),

 dict(n=7, area="vSphere", title="vCenter withholds password values, so an empty read looks like a failure",
   symptom="After deploying, <code>vm props list</code> showed <code>guestinfo.password —</code>. Every other "
           "property had landed. It looked like the injection had partly failed.",
   cause="vCenter <em>promotes</em> a property whose key contains 'password' to <code>type=\"password\"</code> "
         "at import — even though the descriptor declared <code>string</code> — and then never returns its "
         "value on read.",
   fix="Fetch the property types alongside the values and print <em>(withheld by vSphere)</em> for "
       "password-typed properties.",
   why="A dash reads as 'not set'. This is the difference between an operator trusting the tool and spending "
       "an hour re-injecting a value that was already there.",
   tag="surprise"),

 dict(n=8, area="REST", title="The <code>create_spec</code> wrapper belongs to the old API",
   symptom="Creating a tag category returned <code>400 UNEXPECTED_INPUT: Found unexpected fields "
           "[create_spec]</code>.",
   cause="The modern <code>/api/</code> endpoints take create fields at the top level. The "
         "<code>create_spec</code> wrapper is the older <code>/rest/com/vmware/…</code> convention, and most "
         "examples online still show it.",
   fix="Send the fields flat. Verified by probing both shapes against 8.0.3 before changing the code.",
   why="Probing took one command and removed the guesswork. The comment in <code>rest.py</code> records the "
       "version it was verified against, because this is exactly the sort of thing that differs again later.",
   tag="api-drift"),

 dict(n=9, area="Test harness", title="My own safety guard did not guard",
   symptom="A live run I killed at a two-minute timeout left an imported template, a clone and a folder "
           "behind on the lab.",
   cause="Guard 4 ('mutating tests need <code>--live-mutating</code>') was implemented as a <em>fixture</em>. "
         "Tests that happened to use it were gated; <code>test_template_sync_and_deploy</code> did not use "
         "it, so a plain <code>pytest -m live</code> started a full OVA import. A marker is a label, not a "
         "gate.",
   fix="Moved the gate into <code>pytest_collection_modifyitems</code>, where it applies to every collected "
       "item regardless of fixtures. Added <code>sweep_stale()</code> for objects a killed run leaves behind, "
       "and documented that <code>atexit</code> does not survive SIGKILL.",
   why="This is the worst class of bug in the whole build: a safety mechanism that reports success while not "
       "protecting anything. The run-scoped prefix is what made the orphans findable and removable "
       "afterwards — defence in depth earning its keep.",
   tag="worst"),

 dict(n=10, area="Output", title="Piping mangled every table",
   symptom="<code>zcli-vsphere env list | less</code> squeezed columns to 80 cells and truncated headers to "
           "<code>VE…</code> and <code>SY…</code>.",
   cause="Rich falls back to 80 columns when stdout is not a TTY.",
   fix="Non-TTY output assumes 120 columns; a real terminal still uses its own width. Also dropped PORT and "
       "SYNC from <code>env list</code> — both are in <code>env info</code> and almost never non-default.",
   why="Found by reading my own piped test output rather than by a test. Worth recording as a reminder that "
       "'it looks fine in my terminal' is not the same as 'it works'.",
   tag="polish"),

 dict(n=11, area="UX", title="<code>-y</code> only worked before the subcommand",
   symptom="<code>vm off web01 -y</code> → <em>Error: No such option: -y</em>, though the documentation shows "
           "it trailing.",
   cause="<code>-y</code> was declared only on the global callback, and Click parses options per level.",
   fix="Declared on each destructive command as well, ORed with the global.",
   why="Trailing is how people actually type it, and how every example in the spec reads.",
   tag="polish"),

 dict(n=12, area="UX", title="A single failure hid its own reason",
   symptom="<code>vm shutdown</code> on a VM without Tools printed <em>0 ok · 1 failed</em> and then "
           "<em>all 1 failed</em> — never the actual reason or the fix.",
   cause="The bulk reporter collected error <em>strings</em> and wrapped them in a generic error.",
   fix="Keep the exception objects. With exactly one target, re-raise the original so its message, detail and "
       "hint all reach the operator; suppress the tally that would otherwise sit above it.",
   why="Bulk reporting is right for twenty VMs and wrong for one. The single case is the common one.",
   tag="polish"),

 dict(n=13, area="Explorer", title="Hosts &amp; Clusters cannot be built from inventory paths",
   symptom="The explorer's Hosts &amp; Clusters lens showed hosts but never the VMs under them.",
   cause="A VM's inventory path lives under <code>/DC/vm/…</code>, but the vSphere client shows it under its "
         "<em>host</em>. Path prefixes cannot express that relationship.",
   fix="Parenthood became per-lens: Hosts &amp; Clusters takes the edge from <code>runtime.host</code>, the "
       "others derive it from the nearest showable path ancestor — which also skips vSphere's four hidden "
       "root folders for free.",
   why="It also explains why parenthood must not be a field on the object: the same vApp legitimately has two "
       "parents depending on which question you are asking.",
   tag="design"),

 dict(n=14, area="Snapshots", title="A relative timestamp made a snapshot test flaky",
   symptom="The environment-manager snapshot passed on the update run and failed on the very next verify run.",
   cause="<code>LAST OK</code> renders <em>7h ago</em>, computed from <code>now()</code>.",
   fix="The snapshot fixture leaves <code>last_ok</code> unset so it renders <em>never</em>; the formatter is "
       "unit-tested directly instead.",
   why="Caught only because I re-ran the suite instead of trusting the first green. Snapshot tests are worth "
       "having precisely because they are strict — so anything time-dependent has to be kept out of them.",
   tag="caught-by-test"),

 dict(n=15, area="Devices", title="A bare VM has no SCSI controller",
   symptom="<code>vm disk add</code> refused: <em>has no SCSI controller</em>.",
   cause="Freshly created VMs have no controller, and my code required one to exist.",
   fix="Add a <code>ParaVirtualSCSIController</code> in the same reconfigure, using pyvmomi's negative-key "
       "convention so the new disk can reference a controller that does not exist yet.",
   why="Refusing would have been technically correct and useless. The operator asked for a disk.",
   tag="polish"),

 dict(n=16, area="TUI", title="Pressing <kbd>t</kbd> appeared to do nothing",
   symptom="The environment manager's test action streamed its probe correctly, but the pane looked unchanged.",
   cause="The pane rendered the environment's field list first, so the probe output landed below the fold.",
   fix="Probe output replaces the field list while a test is running.",
   why="An action that gives no feedback reads as broken, which is worse than an action that fails loudly.",
   tag="polish"),

 dict(n=17, area="Security", title="A dry run printed a password in plaintext",
   symptom="<code>vm deploy --dry-run</code> showed the catalog's root password in full.",
   cause="The sync plan masked secrets; the deploy plan was written later and did not.",
   fix="Masked. Both plans now share the same rule.",
   why="A dry run is the output most likely to be pasted into a ticket, precisely because nothing was changed.",
   tag="security"),

 dict(n=21, area="TUI", title="Enter collapsed the tree instead of opening the object",
   symptom="Pressing <kbd>Enter</kbd> on a VM in the explorer expanded or collapsed the branch. The footer "
           "said <em>enter detail</em>, so the label was a promise the app did not keep.",
   cause="Textual's <code>Tree</code> binds <kbd>Enter</kbd> to <code>select_cursor</code>, which toggles the "
         "node. A screen-level binding cannot override a focused widget's own binding, so declaring one had "
         "no effect.",
   fix="Subclassed <code>Tree</code> as <code>ObjectTree</code>, rebinding <kbd>Enter</kbd> to post an "
       "<em>Open</em> message and moving expansion to <kbd>Space</kbd> alongside the arrows. Then built the "
       "screen the label had been promising: a full per-type detail view with an actions pane beside it.",
   why="Expansion already had two keys; <kbd>Enter</kbd> on a selected object should show the object. A test "
       "now asserts the two bindings, because this is invisible until someone presses the key.",
   tag="ux"),

 dict(n=22, area="TUI", title="Both managers were unreachable in practice",
   symptom="There was no way to find the connection manager or the template manager. Both worked — "
           "<kbd>Ctrl+E</kbd> and <kbd>8</kbd> — but nothing on screen said so.",
   cause="Every footer listed navigation keys and omitted the two screens an operator needs first: the one "
         "that configures environments and the one that configures templates.",
   fix="Added them to every footer, added a <kbd>?</kbd> help overlay listing every key grouped by task, and "
       "made a search result open the object rather than merely switching to its list.",
   why="A keystroke nobody can discover is the same as a missing feature. That is the whole bug: no code was "
       "broken, and the capability was still absent from the operator's point of view. A unit test now "
       "asserts the overlay names both managers.",
   tag="discoverability"),

 dict(n=23, area="TUI", title="The detail screen crashed on fixture data",
   symptom="Opening any object in the snapshot tests raised <code>KeyError: 'obj'</code>.",
   cause="The detail view enumerated devices straight off the live managed object. Fixture rows carry every "
         "collected property but no live object, and so would a stale cache entry.",
   fix="Treat the managed object as optional: show every collected property, and skip only the parts that "
       "genuinely need a live call.",
   why="It also makes the real app more robust — a template destroyed while its detail screen is open now "
       "degrades to a partial view instead of throwing.",
   tag="caught-by-test"),

 dict(n=24, area="Textual", title="A checkbox looked checked when it was not",
   symptom="An environment with TLS verification <em>off</em> showed <code>TLS: skip</code> in the list, but "
           "opening it for editing displayed a ticked <em>verify certificate</em> box. Two screens, "
           "contradicting each other about a security setting.",
   cause="Not the logic — the widget's <code>value</code> was correctly <code>False</code>. Textual's "
         "<code>Checkbox</code> draws <code>▐X▌</code> in <em>both</em> states and distinguishes them purely "
         "by the X's colour. My CSS coloured <code>.toggle--button</code> amber unconditionally, so on and off "
         "became pixel-identical.",
   fix="Replaced it with a <code>Toggle</code> that renders <code>[x]</code> or <code>[ ]</code> — the same "
       "box every list in the app draws, and the framework's checkbox is no longer imported anywhere.",
   why="Restoring the colour rule would have fixed this instance and left the design fragile: state carried "
       "by colour alone is unreadable to a colourblind operator, invisible on some terminal themes, and "
       "impossible to verify in a text snapshot — which is precisely why my own tests had not caught it. A "
       "glyph plus a word cannot be misread. A test now asserts the two states differ <em>in text</em>.",
   tag="worst"),

 dict(n=25, area="TUI", title="Guessed column widths truncated real data",
   symptom="The connection manager cut off <code>administrator@cloud.zpod.io</code>.",
   cause="I had hard-coded a 26-cell username column. The real value is 27.",
   fix="Measure the content: each column is sized to its widest cell, header included.",
   why="Any guessed width is wrong for somebody. Measuring cannot be.",
   tag="polish"),

 dict(n=26, area="TUI", title="One marker tried to mean two different things",
   symptom="The dot beside an environment was hard to see, and did not answer the question the screen exists "
           "to answer: <em>which environment am I actually talking to?</em>",
   cause="A single amber dot marked the saved <em>default</em>. Whether the session was connected to it was "
         "only visible in the header, and not per row.",
   fix="Two markers with a legend: a green <code>●</code> for the environment this session is connected to, an "
       "amber <code>▸</code> for the saved default, and an explicit warning line when nothing is connected.",
   why="Default and connected are genuinely different facts that routinely disagree — after "
       "<kbd>Ctrl+E</kbd> and a switch, they always do.",
   tag="ux"),

 dict(n=27, area="Config", title="A field nobody could explain",
   symptom="\"Why is there a Datacenter setting?\" — asked while looking at the environment form.",
   cause="I had exposed an optional override for multi-datacenter vCenters on a form where every other field "
         "is required.",
   fix="Removed from the form. It is auto-detected, and <code>env add --datacenter</code> still covers the "
       "rare multi-datacenter case.",
   why="A field that prompts \"why is this here?\" is costing more attention than it saves. The capability "
       "did not need to be removed, only the prompt for it.",
   tag="polish"),

 dict(n=28, area="Textual", title="Enter in the connection manager did nothing at all",
   symptom="Pressing <kbd>Enter</kbd> on an environment produced no reaction whatsoever. "
           "<kbd>t</kbd> (test) worked fine, which made it look like a problem with connecting.",
   cause="The same trap as issue 21, in a screen I had not fixed. <code>DataTable</code> binds "
         "<kbd>Enter</kbd> to its own <code>select_cursor</code>, so a focused table swallows the key and the "
         "screen's <code>enter → connect</code> binding never runs. The keypress became a "
         "<code>RowSelected</code> message that nothing handled. <kbd>t</kbd> worked precisely because "
         "DataTable has no <kbd>t</kbd> binding, so it bubbled up.",
   fix="Handle <code>on_data_table_row_selected</code>, as the flat list views already did. Added a test that "
       "asserts <em>every</em> screen declaring an <code>enter</code> binding alongside a table also handles "
       "the message.",
   why="Fixing the one screen would have left the next table screen to rediscover it. The test is the actual "
       "fix; the handler is just this instance. Also added a <em>connecting …</em> line, because a silent "
       "second of network latency reads as 'nothing happened' too.",
   tag="latent"),

 dict(n=29, area="TUI", title="A refresh silently moved the selection",
   symptom="Selecting the second environment, pressing <kbd>s</kbd> to make it the default, then "
           "<kbd>Enter</kbd> — and connecting to the <em>first</em> one.",
   cause="Sizing columns to their content means clearing the table, which resets the cursor to row 0. The "
         "default marker moved correctly, so the screen looked right while the cursor had quietly jumped.",
   fix="Remember the selected environment by name across a reload and restore it afterwards.",
   why="Found only because the previous fix let me press Enter at all — one bug was hiding the next. This is "
       "the dangerous kind: every visible signal said the right thing and the action targeted something else.",
   tag="worst"),

 dict(n=30, area="vSphere", title="A VMkernel port on a DVS reports no portgroup",
   symptom="Building the host detail view, every VMkernel port showed an empty portgroup — including "
           "<code>vmk0</code>, which plainly sits on a distributed portgroup.",
   cause="<code>HostVirtualNic.portgroup</code> is a <em>standard</em>-switch field. On a DVS it is an empty "
         "string and the real binding lives in "
         "<code>spec.distributedVirtualPort.portgroupKey</code> — an opaque key, not a name.",
   fix="Read both, and resolve the key through the network rows the session has already cached, so naming it "
       "costs no extra call.",
   why="Three of vSphere's shapes needed the same treatment here: uplinks arrive as "
       "<code>key-vim.host.PhysicalNic-vmnic0</code> and service bindings as "
       "<code>management.key-vim.host.VirtualNic-vmk0</code>. Normalising them in one place keeps that "
       "ugliness out of the view code.",
   tag="surprise"),

 dict(n=31, area="TUI", title="The topology drew its trunk from the wrong row",
   symptom="With four portgroups and two uplinks, the diagram put one uplink above the junction and one at "
           "it, so the trunk appeared to leave from a portgroup rather than from the bus.",
   cause="Uplinks were indexed from row 0 while the portgroup bracket's junction sat at its midpoint.",
   fix="Anchor uplinks to the junction row and bracket them as a bundle, so several NICs read as one team "
       "leaving the switch.",
   why="The point of the diagram is the shape, not the data — the same facts are already listed underneath. "
       "A shape that is subtly wrong is worse than a list. Unit tests now assert the bracket for one "
       "portgroup, for many, and for more uplinks than portgroups.",
   tag="ux"),

 dict(n=32, area="vCenter parity", title="The uplink portgroup is not a tenant network",
   symptom="<code>DSwitch-DVUplinks-20</code> appeared in the topology alongside real networks.",
   cause="It is a portgroup like any other as far as the API is concerned — but it carries the uplinks "
         "themselves, and vCenter's own networking view hides it.",
   fix="Filter it out using the switch's <code>config.uplinkPortgroup</code> list.",
   why="Matching what the vSphere client shows matters more than matching what the API returns. An operator "
       "comparing the two screens should not have to explain a discrepancy to themselves.",
   tag="polish"),

 dict(n=33, area="Design", title="One colour rule instead of per-screen guesses",
   symptom="\"connected\" was green in one place and plain ink in another; usage bars jumped between three "
           "fixed buckets; MAC addresses and IPs looked like every other字 of text.",
   cause="Each view had chosen its own colours as it was written. Nothing was wrong individually and the "
         "whole was inconsistent.",
   fix="A single rule in one module: <code>state_colour()</code> maps every state vocabulary vSphere uses — "
       "<code>connected</code>, <code>poweredOn</code>, <code>True</code>, <code>ok</code> — onto green good "
       "/ red bad / orange warning / blue unknown. <code>gradient()</code> interpolates usage from green "
       "through amber at 60%, orange at 80% to red at 100%. MAC addresses and IPs get their own recognisable "
       "hues, and each VMkernel service its own tag colour.",
   why="Anything unrecognised deliberately reads blue rather than red: an unfamiliar state is not an alarm. "
       "The gradient interpolates rather than stepping because 79% and 81% are not meaningfully different, "
       "and a hard boundary implies they are.",
   tag="design"),

 dict(n=34, area="Testing", title="I asserted the wrong thing about my own gradient — twice",
   symptom="A test claiming red rises and green falls across the ramp failed. Rewritten to assert green "
           "falls, it failed again.",
   cause="Amber is both <em>redder</em> and <em>greener</em> than the starting green, so red peaks mid-ramp "
         "and green rises slightly before dropping. Neither raw channel is monotonic.",
   fix="Assert warmth — red relative to green — which does increase at every step and is what actually "
       "corresponds to \"this is getting worse\".",
   why="Both failures were the test being wrong, not the code, and printing the actual channel values took "
       "seconds where reasoning about it had already been wrong twice. Worth recording because the "
       "temptation was to bend the palette to fit the assertion.",
   tag="caught-by-test"),

 dict(n=35, area="UX", title="A console link that could not be used from a console",
   symptom="\"I see l console link but it is empty — what is this exactly, as we are in a console we can't "
           "do much with this.\"",
   cause="The URL generated correctly. It is roughly 200 characters and was being written into a one-line "
         "status bar, where it was unreadable and unselectable — and the criticism went further: a link is "
         "worth nothing in a TUI unless you can copy or open it.",
   fix="A dedicated pane showing both links in full and wrapped, with keys to copy either, a key to open the "
       "web one in a local browser, and a plain statement of what each is for. Opening is refused over SSH, "
       "where there is no local browser and the call would silently succeed on the wrong machine.",
   why="It also now says the ticket is one-shot and short-lived, and points at send-keys for keyboard access "
       "without a browser at all — which is usually the real need.",
   tag="ux"),

 dict(n=36, area="UX", title="q quit the whole app from a detail page",
   symptom="Pressing <kbd>q</kbd> while looking at a VM exited the application.",
   cause="A single global binding straight to quit.",
   fix="<kbd>q</kbd> pops a screen when there is one to pop and only exits at the top level, matching "
       "<kbd>Esc</kbd> everywhere below the root.",
   why="The muscle memory is \"q closes this\", not \"q closes everything\". Also moved the template "
       "manager from <kbd>8</kbd> to <kbd>Ctrl+T</kbd> so it sits beside <kbd>Ctrl+E</kbd> — the two "
       "configuration screens now share a shape.",
   tag="polish"),

 dict(n=37, area="UX", title="\"31 VMs\" answers the wrong question",
   symptom="A network or datastore detail view reported a count and nothing else.",
   cause="The row already carried every attached VM's moref; only the length was being shown.",
   fix="List them — name, power state, address and folder — resolved through the session cache, so naming "
       "them costs no extra call.",
   why="Nobody opens a portgroup to learn that thirty-one VMs use it. They open it to find out <em>which</em>.",
   tag="ux"),

 dict(n=38, area="Textual", title="The arrow keys never expanded anything",
   symptom="\"What is the shortcut for expand? I see two arrows, but my left and right arrows do "
           "nothing.\" The footer had said <em>→← expand</em> since the first version.",
   cause="Textual's <code>Tree</code> ships <kbd>shift+left</kbd> and <kbd>shift+right</kbd> for parent "
         "navigation and <em>no plain left/right bindings at all</em>. I had documented a key that was never "
         "bound.",
   fix="Bound them, with the behaviour every file manager has: right opens a closed branch or descends into "
       "an open one, left closes an open branch or steps out to the parent.",
   why="Worse than a broken feature — a footer that lies costs trust in every other hint on it. A test now "
       "asserts both bindings exist.",
   tag="worst"),

 dict(n=39, area="Navigation", title="Two shortcuts opened the same screen",
   symptom="\"I see no difference between shortcut 1 and 2.\" There was none.",
   cause="<kbd>1</kbd> mapped to the explorer with the hosts lens and <kbd>2</kbd> to the explorer with its "
         "default lens — which was the hosts lens.",
   fix="One explorer on <kbd>1</kbd>. Hosts and clusters merged from two flat lists into a single two-level "
       "tree, since a host is only meaningful inside its cluster and the split forced you to cross-reference "
       "two screens to answer one question. The freed keys became the alarms and tasks panes.",
   why="The parity test caught the knock-on immediately: one numbered view now serves <em>two</em> object "
       "types, which it had no concept of. Rather than weaken the assertion I taught it about composite "
       "views, so it still fails if a type becomes unreachable.",
   tag="ux"),

 dict(n=40, area="Monitoring", title="Consumed and active memory tell opposite stories",
   symptom="A cluster view showing a single memory figure cannot answer \"is this cluster full?\".",
   cause="vCenter reports <em>consumed</em> memory in <code>quickStats</code>, but <em>active</em> memory "
         "only through the performance counters, which have to be resolved by name first.",
   fix="Query both through <code>PerfManager</code> in one call for all hosts, and show them as separate "
       "bars at cluster and per-host level.",
   why="On the test lab the difference is stark: <strong>70 GB consumed (49%) against 16 GB active "
       "(11%)</strong>. Reading only consumption says the cluster is half full; reading only activity says "
       "it is nearly idle. Both are true, and a capacity decision needs the pair.",
   tag="design"),

 dict(n=41, area="Monitoring", title="Progress is not usage, and must not share its colours",
   symptom="Building the live task pane, the obvious move was to reuse the usage gradient for progress bars.",
   cause="Both are percentages, so they look like the same widget.",
   fix="A separate ramp: cyan while running, green at completion.",
   why="A task at 90% is nearly <em>done</em> — good news. A datastore at 90% is nearly <em>full</em> — bad "
       "news. The same number means opposite things, so painting a finishing task red would be actively "
       "misleading. A test pins the distinction.",
   tag="design"),

 dict(n=42, area="Troubleshooting", title="A list of VMs on a network is not enough to debug one",
   symptom="The portgroup view named the attached VMs but not the interfaces attached.",
   cause="It listed VM objects, which is the level the reference is stored at.",
   fix="Show the NIC and MAC on <em>this</em> network, and the VM's other NICs dimmed alongside, with their "
       "networks and connection state.",
   why="Chasing an ARP problem means knowing the MAC on the segment in question. The dimmed rows matter "
       "just as much: a VM answering on the wrong interface is exactly the failure this view is for, and it "
       "is invisible if you only show the matching NIC.",
   tag="ux"),

 dict(n=19, area="vSphere", title="A host portgroup is not instantly visible to vCenter",
   symptom="The live test created a standard portgroup and immediately failed to resolve it — "
           "<em>no object named</em> the run-prefixed name it had just used.",
   cause="<code>HostNetworkSystem.AddPortGroup</code> changes the host's own configuration. vCenter picks it "
         "up as a <code>vim.Network</code> object shortly afterwards — but not synchronously. Invalidating "
         "my cache did not help, because the object genuinely was not there yet.",
   fix="Added <code>inventory.await_object()</code>, which retries the resolve for up to 30 s, and used it "
       "for objects that were just created on a host.",
   why="The first instinct was to blame the cache and add another invalidation. Distinguishing 'my cache is "
       "stale' from 'vCenter does not know yet' is the difference between a fix and a flaky test.",
   tag="eventual-consistency"),

 dict(n=20, area="Export", title="The manifest was written but never reported",
   symptom="The round-trip test asserted <em>a manifest is always written</em> and failed, even though "
           "<code>tar tf</code> plainly showed the <code>.mf</code> inside the archive.",
   cause="The manifest was added to the archive but never appended to the returned file list, so nothing "
         "downstream could confirm it existed.",
   fix="Record it alongside the other files, with its own SHA-256.",
   why="A cosmetic-looking gap in returned metadata is exactly what a contract test should catch. Had the "
       "test only checked <code>target.exists()</code>, the omission would have shipped.",
   tag="caught-by-test"),

 dict(n=18, area="Click", title="<code>vapp order NAME</code> and <code>vapp order set</code> cannot coexist",
   symptom="<code>vapp order set …</code> → <em>Error: No such command</em>, naming the vApp the "
           "positional argument had swallowed.",
   cause="A Typer group with a positional argument on its callback is ambiguous with its own subcommands: "
         "Click reads the name as a subcommand.",
   fix="Two flat commands, <code>vapp order</code> and <code>vapp order-set</code>. A documented deviation "
       "from the spec's <code>vapp order set</code>.",
   why="The alternative was fighting the parser for a cosmetic win. Recorded as a deviation rather than "
       "quietly shipped.",
   tag="deviation"),

 dict(n=43, area="Monitoring", title="Polling a task pane is both wasteful and lossy",
   symptom="The recent-tasks pane refreshed every 2 s. It worked, but it asked the vCenter for the whole "
           "task list eighty times a minute whether or not anything had happened.",
   cause="Polling was the obvious first implementation. The real cost only became visible when measured: "
         "a snapshot on the test lab went <code>queued → running → 0% → 100% → success</code> in "
         "<strong>0.6 s</strong>, so a 2 s poll saw the task appear and finish and none of the middle.",
   fix="A dedicated <code>PropertyCollector</code> with a <code>TraversalSpec</code> from "
       "<code>TaskManager.recentTask</code> down to <code>vim.Task</code>, and a worker thread blocked in "
       "<code>WaitForUpdatesEx</code>. vCenter pushes each change as it happens.",
   why="Measured against the lab, the first update now arrives <strong>0.04 s</strong> after the task is "
       "fired, and the pane renders it within <strong>0.18 s</strong> — against up to 2 s before, with the "
       "progress arc simply missing. Idle costs nothing at all: the call blocks server-side instead of "
       "returning an unchanged list. A live test fails if the first update takes longer than 1.5 s, which "
       "is precisely the threshold a reintroduced poll could not meet.",
   tag="performance"),

 dict(n=44, area="vSphere", title="A pushed update is a delta, not a snapshot",
   symptom="Merging updates wrongly produced rows with a progress bar but no task name — and the pane still "
           "rendered, so nothing looked broken.",
   cause="<code>WaitForUpdatesEx</code> is incremental by design: <code>enter</code> carries the whole "
         "object, <code>modify</code> carries <em>only the fields that changed</em>. Treating a "
         "<code>modify</code> as the current state discards everything that arrived with <code>enter</code>.",
   fix="The watcher keeps its own per-task dict and merges each change into it; <code>leave</code> removes "
       "the task. Seven unit tests cover the merge with hand-built updates, needing no vCenter.",
   why="This is the class of bug a screenshot cannot catch, because the failure renders. Testing the merge "
       "directly rather than through the UI was the point — the fields most likely to be lost are the ones "
       "that only ever arrive once, at <code>enter</code>.",
   tag="caught-by-test"),

 dict(n=45, area="Textual", title="Leaving the pane mid-connect leaked the watcher",
   symptom="Found by reading the wiring, not by a failure: nothing was visibly wrong.",
   cause="The worker assigned <code>self._watcher</code> <em>after</em> <code>start()</code> returned. "
         "Leaving the screen during that window ran <code>on_unmount</code> first, which saw "
         "<code>None</code> and stopped nothing — then the assignment landed and the loop ran forever, "
         "holding a thread and a server-side collector nobody would ever destroy.",
   fix="An explicit <code>_closing</code> flag set by <code>on_unmount</code>, checked after "
       "<code>start()</code> and in the loop condition.",
   why="Teardown that keys off an object reference is only correct if the reference is guaranteed to be set "
       "first, and here it was not. The leak would have been invisible in a short session and obvious after "
       "an hour of switching panes.",
   tag="lifecycle"),

 dict(n=46, area="Layout", title="The two new panes were wider than the terminal",
   symptom="Screenshotting the alarm and task panes for the first time showed the right-hand columns "
           "sliced off: <code>TYPE</code> cut mid-word, usernames reduced to <code>CLO</code>.",
   cause="Both tables were given generous fixed column widths that summed to well over the 100 columns "
         "every screenshot and every other screen in the app is built for. Nothing failed — a "
         "<code>DataTable</code> simply scrolls sideways — so the suite stayed green.",
   fix="Sized both to the real budget. The alarm pane's acknowledgement column became a <code>✓</code> and "
       "a dimmed row; the task pane drops the user's domain, since the operator knows which one they are "
       "logged into and the distinguishing part is on the right.",
   why="This is the same defect as the truncated username in the connection manager, and it survived a "
       "green test run because a table that scrolls is not an error. Adding SVG snapshots of both panes is "
       "what turned it from invisible into obvious, which is the argument for screenshotting every screen "
       "rather than only the ones that seem likely to break.",
   tag="caught-by-test"),

 dict(n=47, area="Layout", title="Per-host metrics were laid out for the wrong terminal",
   symptom="Per-host cluster rows showed a CPU bar but memory as bare numbers, so comparing hosts meant "
           "doing arithmetic in your head — which is what a bar exists to avoid. Adding the two memory "
           "bars then pushed the row past the pane and it wrapped, and the first fix split every host "
           "across two lines even on a terminal with room to spare.",
   cause="Both attempts picked a layout at authoring time. The pane is whatever the terminal leaves after "
         "the 40-cell actions pane, so a fixed choice is wrong at one end or the other: one line wraps at "
         "100 columns, two lines waste half the width at 160.",
   fix="Measure instead. The table needs 119 columns; above that each host is one row — "
       "<code>HOST · CPU · MEM CONSUMED · MEM ACTIVE · NET</code> under a header, which lets the "
       "per-metric labels come off every row — and below it the same four metrics fold onto two lines. "
       "<code>on_resize</code> redraws only when a resize actually crosses that threshold, because "
       "rebuilding the page re-reads performance counters.",
   why="A header pays for itself twice: it names the columns and it removes thirteen cells of repeated "
       "labels per host, which is most of what made the single row fit. Host names also lose their domain "
       "— identical on every row in a cluster, so it was spending fourteen cells on nothing to compare. "
       "Verified by rendering the real cluster at 100, 119, 120 and 145 columns, and by driving a live "
       "resize through all three transitions.",
   tag="design"),

 dict(n=48, area="Textual", title="The first <kbd>q</kbd> on the dashboard opened a black screen",
   symptom="Pressing <kbd>q</kbd> at the top level did not quit. The terminal went black and stayed there; "
           "a second <kbd>q</kbd> exited, which read as the app being slow.",
   cause="<code>q</code> pops a screen when there is one to go back to and exits otherwise, and the test "
         "for &ldquo;otherwise&rdquo; was <code>len(screen_stack) &gt; 1</code>. But Textual always keeps "
         "its own default screen at the bottom of the stack, so this app's root view sits at depth "
         "<strong>2</strong>, not 1. The first press popped the root view onto that blank default screen — "
         "which is the black terminal — and only the second press saw depth 1 and exited.",
   fix="Compare against depth 2, with the reason written down next to it. Two tests: <kbd>q</kbd> on the "
       "root view leaves the app not running, and <kbd>q</kbd> on a pushed detail page returns to the root "
       "instead of quitting.",
   why="It looked like slowness and was actually an off-by-one against a framework detail — the sort of "
       "thing that stays misdiagnosed because the symptom (&ldquo;it is slow&rdquo;) points somewhere "
       "else entirely. Exit was separately measured at 0.78 s with no worker threads left alive, "
       "including from the pane that holds a blocking <code>WaitForUpdatesEx</code> — so there was never "
       "anything slow to fix.",
   tag="off-by-one"),

 dict(n=49, area="Density", title="A datastore page is a list of VMs, not a list of disks",
   symptom="On the lab datastore one VM has seventeen disks, so its per-disk lines pushed every other VM "
           "off the screen. The page is meant to answer <em>which VMs live here</em>.",
   cause="The disks were always expanded. That is the right level of detail for one VM and the wrong one "
         "for a datastore holding thirty.",
   fix="Collapsed by default to one row per VM, with <kbd>e</kbd> to expand. The collapsed row still "
       "answers the datastore's question — <code>3 disks · 112 GB here</code>, or "
       "<code>2 of 5 disks · 300 GB here</code> when a VM straddles datastores. Disk reads are cached per "
       "screen so toggling does not re-read every VM's hardware.",
   why="Saying <em>all disks (17)</em> and <em>17 here</em> is the same fact twice, so only a straddling "
       "VM — the case actually worth noticing — gets the longer form. The key is handled in "
       "<code>on_key</code> rather than as a screen binding, because <kbd>e</kbd> is an action key on "
       "other object types and a binding would have to out-guess that; a datastore has no actions.",
   tag="ux"),

 dict(n=50, area="Monitoring", title="Two VM counters that quietly report nothing",
   symptom="The new per-VM dashboard showed <code>disk 0.00 MB/s</code> for every VM, and network traffic "
           "that was plainly flowing read as <code>0.00 MB/s</code> too.",
   cause="Two separate mistakes. <code>disk.usage.average</code> is not a counter a VM publishes at all — "
         "querying <code>QueryAvailablePerfMetric</code> on a real VM lists "
         "<code>virtualDisk.read.average</code> and <code>virtualDisk.write.average</code> instead. And "
         "the throughput was formatted in MB/s, so a guest doing 6 KB/s rendered as 0.00.",
   fix="Ask for the counters a VM actually has — read and write separately, plus "
       "<code>disk.maxTotalLatency</code>, which is the number that says whether the storage is coping — "
       "and pick the unit from the value.",
   why="A row that is permanently zero is worse than no row: it reads as a measurement, not as a gap. "
       "Both were caught by querying the live vCenter for what it would actually answer rather than "
       "trusting that a counter named <code>disk.usage</code> means the same thing on every entity.",
   tag="caught-by-test"),

 dict(n=51, area="Design", title="Always-on red stops meaning anything",
   symptom="Every long-running VM showed <strong>mem consumed 100%</strong> in red.",
   cause="Consumed memory went onto the shared usage gradient, where red means <em>closer to full is "
         "worse</em>. At VM level the denominator is the guest's own configured memory, which it is "
         "entitled to use all of — so 100% is the ordinary steady state, not a warning.",
   fix="CPU, active memory and storage keep the gradient. A VM's consumed memory gets a flat cyan bar and "
       "reads <code>24.1 / 24.0 GB on the host</code>. Ballooned and swapped memory appear as their own "
       "row, and only when non-zero — those are the actual pressure signals.",
   why="The same argument as the task progress bar in issue&nbsp;41: two things can both be percentages "
       "and still not mean the same thing. The cluster page keeps the gradient on consumed memory, where "
       "the denominator is finite host memory and filling it genuinely is worse.",
   tag="design"),

 dict(n=52, area="Layout", title="A second address landed in the label column",
   symptom="A VM with two addresses rendered the second one flush left, under the label rather than under "
           "the first address.",
   cause="Extra addresses were emitted with a blank label, and a blank label means something specific to "
         "the renderer: <em>full width, this row does its own alignment</em>. The topology diagram and the "
         "attached-VM lists depend on that, so the renderer was right and the caller was wrong.",
   fix="A named sentinel, <code>CONTINUED</code> — a label of one space. It is truthy, so it pads to the "
       "label column and prints nothing, which is exactly what a continued value wants. No renderer change, "
       "so nothing that relied on the blank-label rule moved.",
   why="The tempting fix was to make the renderer align blank labels by default, which would have silently "
       "shifted the topology diagram, the alarm lines and both attached-VM lists sixteen cells right and "
       "wrapped them. Two different intentions were sharing one representation; the fix was to name the "
       "second one.",
   tag="ux"),

 dict(n=53, area="UX", title="Values you can see but not take",
   symptom="Addresses, MACs and hostnames were on screen and had to be retyped into an SSH command or a "
           "ticket by hand.",
   cause="Only the inventory path and the moref were copyable, which are the two values a script already "
         "has and a human rarely wants.",
   fix="<kbd>Ctrl+Y</kbd> opens a copy list built per object type: for a VM its IP, hostname, every guest "
       "address and NIC MAC, and its UUID; for a host every VMkernel address and MAC with the management "
       "port marked, plus every physical NIC. One key per entry, ordered by what you actually reach for — "
       "an address before a moref.",
   why="Two guards worth stating: a blank value is never offered, because copying an empty string reports "
       "success and puts nothing on the clipboard; and duplicates are collapsed, since a VM's primary IP "
       "usually appears again in the per-NIC list. Values keep the colours they have elsewhere, so a MAC "
       "still looks like a MAC in the chooser.",
   tag="ux"),

 dict(n=54, area="Parity", title="The Template Manager's footer was entirely fiction",
   symptom="Opening the Template Manager worked; then no key did anything. <kbd>a</kbd> to add a template "
           "— the thing the whole catalog workflow starts with — did nothing at all.",
   cause="The screen bound exactly two keys, <kbd>r</kbd> and <kbd>escape</kbd>, while its footer "
         "advertised six: add, edit, refresh-url, sync, force-sync, deploy. It had been built as a viewer "
         "and never finished, and the footer described the intention rather than the code.",
   fix="The catalog CRUD it was promising: add and edit through a form, delete behind a confirmation, "
       "<kbd>R</kbd> to re-read the descriptor from the URL, <kbd>p</kbd> to pre-answer an OVF property, "
       "and <kbd>S</kbd>/<kbd>F</kbd> to sync and force-sync with the resolved plan shown before anything "
       "transfers. The descriptor-merge rule moved out of the CLI into <code>ovf.merge_into</code> so both "
       "front ends keep answered values the same way.",
   why="This is the <em>third</em> footer that promised a key nothing bound — the tree's arrow keys, then "
       "both managers — so it is now a test: mount each screen, read the hints it renders, and fail if any "
       "of them is not in that screen's bindings. A habit that failed three times is not a habit.",
   tag="caught-by-test"),

 dict(n=55, area="Textual", title="<kbd>q</kbd> in a manager quit the whole app",
   symptom="Pressing <kbd>q</kbd> in the Connection or Template Manager exited zcli-vsphere instead of "
           "going back to the dashboard.",
   cause="Both managers are reached with <code>switch_screen</code>, so they <em>replace</em> the root "
         "view rather than stacking on it — the app correctly saw a root screen and quit. They bound "
         "<kbd>escape</kbd> but not <kbd>q</kbd>, so <kbd>q</kbd> fell through to the app.",
   fix="Both now bind <code>escape,q</code> to their own leave action, which switches back to the "
       "explorer — the same thing the alarm and task panes already did.",
   why="Fixing issue 48 made <kbd>q</kbd> quit reliably from the root, which is exactly what exposed this: "
       "the two screens that look like children are not children. Worth stating because the same trap "
       "waits for any future screen reached by switching rather than pushing.",
   tag="off-by-one"),

 dict(n=56, area="Textual", title="A toggle that ate the form's Enter key",
   symptom="In the new snapshot form, tabbing to an option and pressing <kbd>Enter</kbd> flipped the "
           "option instead of creating the snapshot. Nothing errored; the form simply sat there.",
   cause="<code>Toggle</code> bound <code>space,enter</code>. A focused widget's bindings win, so whenever "
         "focus sat on a toggle the form's own submit was unreachable — and the environment form, which "
         "has the TLS toggle, had the same defect.",
   fix="<code>Toggle</code> binds <code>space</code> only. Enter belongs to the form.",
   why="Caught by driving the real form rather than by reading it: the walkthrough pressed Enter, the "
       "screenshot showed the form still open, and the toggle had quietly changed state instead. A widget "
       "that claims a key its container needs is a bug the widget cannot see.",
   tag="lifecycle"),

 dict(n=57, area="Parity", title="Snapshots: a name, and nothing else",
   symptom="The VM page could take a snapshot by name. It could not show the tree, revert, delete, delete "
           "a subtree, or delete all — and neither option that changes what a snapshot <em>is</em>, "
           "memory state and quiescing, had any way in.",
   cause="One action wired to <code>snapshot_create</code> with a name prompt. Every other operation "
         "already existed in <code>ops</code> and was exposed by the CLI, so this was a TUI gap rather "
         "than missing capability.",
   fix="<kbd>n</kbd> now opens a snapshot manager: the tree with the current snapshot marked and chain "
       "depth called out, a create form carrying both options, and revert / delete / delete-with-children "
       "/ delete-all on the selected node, each stating its consequence before it runs.",
   why="Delete-with-children reports how many snapshots it will actually remove, because &ldquo;delete "
       "this one&rdquo; and &ldquo;delete these six&rdquo; are different decisions and the tree is the "
       "only place that distinction is visible.",
   tag="ux"),

 dict(n=58, area="Safety", title="Snapshots removed from the tool entirely",
   symptom="While driving the new snapshot manager through a scripted UI walkthrough, the run deleted a "
           "snapshot on the test vCenter that the operator had taken and I had not — and a later run "
           "issued a guest reboot on the same VM.",
   cause="My walkthrough pressed destructive keys (<kbd>d</kbd>, then <kbd>y</kbd> to confirm) against "
         "whatever row the cursor happened to be on. The live test suite has a guard for exactly this — "
         "everything it touches must be named <code>zcli-vsphere-test-*</code> — but that guard lives in the pytest "
         "fixtures, and an ad-hoc script driving the UI runs outside all of it.",
   fix="At the operator's instruction, snapshot support was removed from both surfaces: the TUI manager "
       "and actions, the <code>snap</code> command group, and every mutating function in "
       "<code>ops</code>. What remains is <code>snapshot_count</code>, used by <code>vm rm</code> to say "
       "what a destroy is about to take with it.",
   why="Two lessons, and the second is the uncomfortable one. A revert or a delete destroys state nothing "
       "else recovers, so a single keystroke in a list is too small a gesture for it. And a safety rule "
       "that only exists inside the test framework is not a safety rule — the scripts I write to "
       "<em>look</em> at the UI reach the same API as the ones I write to test it.",
   tag="incident"),

 dict(n=59, area="UX", title="A console URL you cannot copy is not a console URL",
   symptom="The console pane printed the full ~270-character link, which wrapped over three terminal "
           "lines and could not be selected cleanly.",
   cause="Showing the whole string was treated as showing the information. The middle of it is an opaque "
         "one-shot ticket nobody reads.",
   fix="Display the ends — which say <em>which vCenter</em> and <em>which VM</em> — with the character "
       "count and a pointer to <kbd>^Y</kbd>, which copies it whole through the same chooser as every "
       "other value. The chooser truncates its own display for the same reason.",
   why="The clipboard is the only sane transport for a string like this, so the screen's job is to name "
       "the link, not to reproduce it.",
   tag="ux"),

 dict(n=60, area="Hosts", title="SSH could be seen but not switched",
   symptom="A host page showed its VMkernel services but offered no way to start SSH, and no way to make "
           "it survive a reboot.",
   cause="Never built. ESXi exposes it through <code>ServiceSystem</code>, which nothing in the tool "
         "touched.",
   fix="<code>host service list|start|stop|restart|enable|disable</code> on the CLI — mirroring "
       "<code>govc host.service</code>, including its <code>TSM-SSH</code> key, with <code>ssh</code> and "
       "<code>shell</code> accepted as aliases — and <kbd>s</kbd> on a host page for the same operations "
       "over every service.",
   why="Running and enabled are deliberately separate, because they answer different questions: "
       "<em>is SSH up now</em> and <em>will it still be up after a reboot</em>. Starting the service "
       "without touching its policy is the reason SSH quietly disappears after maintenance, so the screen "
       "states both, in words. Verified against a real host through the whole cycle, and put back the way "
       "it was found.",
   tag="feature"),

 dict(n=61, area="Sync", title="A field the object never had, invented inside a worker thread",
   symptom="<code>sync failed: 'Progress' object has no attribute 'stage'</code> — the transfer died "
           "immediately, at 0%.",
   cause="The TUI's progress line reported <code>progress.stage</code>. <code>Progress</code> carries "
         "<code>item</code>, <code>percent</code>, <code>sent</code>, <code>total</code>, "
         "<code>rate</code> and <code>method</code>, and never had a <code>stage</code>. I wrote the "
         "callback from memory of the CLI's bar rather than from the dataclass.",
   fix="Use the fields that exist, and lift the formatting out of the closure into "
       "<code>progress_line()</code> so a test can hold it against a real "
       "<code>Progress</code>.",
   why="The formatting lived inside a closure inside a worker thread, so a wrong attribute could only ever "
       "surface as a failed transfer of a gigabyte. Anything that formats data pulled from another module "
       "should be reachable without starting a thread. Verified afterwards with a real sync: 960 MB in "
       "54 s, streaming, progress moving the whole way.",
   tag="caught-by-test"),

 dict(n=62, area="UX", title="Eight properties, eight dialogs",
   symptom="Pre-answering an OVA's properties meant <kbd>p</kbd>, pick one from a list, type a value, "
           "confirm — then repeat, seven more times. Adding a template also left the descriptor unread "
           "behind an opt-in toggle, so the properties often were not there to answer at all.",
   cause="Each property was modelled as its own decision. They are not: hostname, address, netmask, "
         "gateway and DNS are a single decision typed in one sitting.",
   fix="Adding a template now always reads the descriptor and goes straight to a sheet holding every "
       "configurable property at once — Tab between fields, Enter saves the lot, an empty field means "
       "<em>ask at deploy</em>, and the OVA's own default is the placeholder. Editing a template's URL "
       "re-reads it and reopens the same sheet, because the recorded properties then describe the "
       "previous OVA.",
   why="Secrets are masked in the editor as well as the catalog sheet — the one screen you open to type a "
       "password should not be the one that displays it.",
   tag="ux"),

 dict(n=63, area="Layout", title="Modals drifted to the top-left corner",
   symptom="The newer dialogs — the copy chooser, the prompt, the template form — opened against the "
           "top-left of the screen while the older ones were centred.",
   cause="Centring had been written per class: <code>EnvFormScreen, ConfirmScreen { align: center middle }</code>. "
         "Every modal added afterwards simply was not in that list.",
   fix="One rule on <code>ModalScreen</code>, which covers every dialog including ones not written yet.",
   why="Placed <em>before</em> the palette's own rule, not after: the command palette deliberately sits at "
       "the top, where a search box belongs, and a blanket rule appended at the end silently dragged it to "
       "the middle. Two snapshot tests caught that within seconds of the change.",
   tag="ux"),

 dict(n=64, area="Templates", title="Cleaning up an environment meant re-uploading a gigabyte",
   symptom="Asked what <kbd>d</kbd> does in the Template Manager: it removes the <em>local</em> catalog "
           "entry only. Nothing removed the synced copy from a vCenter — the only way to get rid of one "
           "was to force-sync a fresh gigabyte over the top of the template you wanted gone.",
   cause="Sync was built as one-way. Deleting the remote copy only ever existed as a side effect of "
         "replacing it.",
   fix="<code>template unsync NAME</code> and <kbd>u</kbd> in the manager: destroy the template on the "
       "connected environment, keep the catalog entry, so <kbd>S</kbd> puts it back. The footer now says "
       "<em>delete local</em> and <em>delete on env</em> rather than a bare <em>delete</em>.",
   why="It carries the same linked-clone refusal as force-sync, and for the same reason: a linked clone's "
       "disks live inside the template, so deleting it corrupts a running VM. That is not a confirmable "
       "risk, so it is a refusal, not a warning — and a test asserts the guard runs before the destroy "
       "rather than after it. Verified as a full round trip through the TUI: sync 960 MB in 48 s, unsync, "
       "vCenter empty again, catalog intact.",
   tag="feature"),

 dict(n=65, area="Layout", title="A confirmation that read like a sentence and wrapped like one",
   symptom="The sync confirmation ran the placement together with middots — <em>uploads 960 MB to "
           "/Datacenter/vm/zcli-templates · NFS-01 · auto</em> — inside a fixed 60-cell box, so the one "
           "line that mattered wrapped and the dialog wasted the space around it.",
   cause="Every confirmation took a single free-text consequence, so facts that are really key/value "
         "pairs had to be flattened into prose before they could be shown.",
   fix="The action moved into the border title, and confirmations gained optional <code>details</code> "
       "rendered as an aligned column. Sync now lists upload size, folder (marked when it will be "
       "created), datastore and transfer method, one per row, and keeps the orange warning line for the "
       "only part that destroys anything — replacing an existing template. The box sizes to its content "
       "between 60 and 76 cells.",
   why="Four short aligned rows are checked at a glance; the same four facts joined by middots have to be "
       "read. Every other confirmation in the app got the tighter frame for free, and the ones with no "
       "details simply do not draw the block.",
   tag="ux"),

 dict(n=66, area="Sync", title="A transfer that owned the screen it was started from",
   symptom="Sync reported percentage, bytes and speed as text in a one-line status bar, blocked the "
           "Template Manager for the minute it ran, and could only ever describe one template.",
   cause="The worker belonged to the screen and wrote into its result line. That makes two things "
         "impossible at once: a second concurrent sync, and walking away.",
   fix="Transfers are app-level workers writing into a job registry the app owns; the catalog row shows "
       "the bar. Several templates sync at once, each on its own row, and leaving the manager no longer "
       "cancels anything.",
   why="The ownership detail is the whole point: a Textual worker is cancelled when the widget that owns "
       "it unmounts, and cancelling mid-lease leaves a half-imported VM and a stranded NFC lease on the "
       "vCenter. Verified by starting a sync, leaving for the explorer, and coming back to a finished "
       "template. The row repaint updates one keyed column rather than reloading — a full reload twice a "
       "second would re-read the encrypted config and the inventory to move a bar.",
   tag="design"),

 dict(n=67, area="Layout", title="A percentage that was never meant to be a float",
   symptom="The new per-row bar read <code>███░░░░░░░ 27.808992192</code>.",
   cause="<code>progress_bar</code> was written for the task pane, where vCenter reports progress as an "
         "integer, so it padded with <code>{percent:&gt;3}</code> instead of formatting. A transfer "
         "computes its own percentage and hands over a float.",
   why="The type hint said <code>int</code> and every existing caller honoured it, so the bug arrived "
       "with the first caller that read the signature as a suggestion. Formatting rather than padding is "
       "correct for both, and a test now pins the fractional case.",
   fix="<code>{percent:&gt;3.0f}</code>, and the signature says <code>float</code>.",
   tag="caught-by-test"),

 dict(n=68, area="Clusters", title="Sorted by luck, and missing the other half of the question",
   symptom="Asked for hosts sorted by name under a cluster, then the VMs by name. The explorer tree "
           "already did both; the cluster <em>page</em> did neither on purpose — its host table happened "
           "to come back in name order, and it listed no VMs at all.",
   cause="The host list was whatever order the property collector returned. It looked sorted on a "
         "three-host lab, which is exactly how an unspecified order survives review. And the page answered "
         "\"how loaded is each host\" without ever answering \"what is in here\".",
   fix="Sort the hosts explicitly, and add a <code>VIRTUAL MACHINES</code> section: every VM in the "
       "cluster by name, with its address, size and the host it is running on.",
   why="Sorted by name rather than grouped by host, because you arrive at a cluster knowing a VM name far "
       "more often than knowing which host it landed on — and the per-host table above already answers the "
       "grouped question. A list whose order is undefined is worse than an unsorted one: it can reorder "
       "between refreshes while being read.",
   tag="ux"),

 dict(n=69, area="Layout", title="A 160 MB VM that read as 0 GB",
   symptom="The new cluster VM list showed the two vCLS agents as <code>0 GB</code>.",
   cause="Memory was formatted in gigabytes unconditionally, and a vCLS agent has 160 MB.",
   fix="Anything under a gigabyte keeps its own unit.",
   why="Zero is a measurement, not a rounding: it reads as missing data on the one row where the operator "
       "is least likely to know the real figure offhand.",
   tag="ux"),

 dict(n=70, area="Explorer", title="A VM does not live on a host",
   symptom="Under a cluster the tree nested every VM beneath the host running it, so finding a VM meant "
           "opening three hosts and reading three lists.",
   cause="The lens mapped a VM's parent to <code>runtime.host</code>, which is where it happens to be "
         "executing.",
   fix="Under a cluster: hosts, then resource pools, then vApps, then every VM in the cluster, each group "
       "by name. Hosts have no children in this lens at all.",
   why="DRS moves a VM between hosts; the cluster does not move. Making the transient fact the "
       "<em>position in a tree</em> means the tree reshuffles under you for reasons that have nothing to "
       "do with what you are looking for — and which host it is on is better as a column, which the "
       "cluster page now has. The group order comes from the hierarchy table itself rather than a second "
       "rule beside it, so changing the shape changes the order with it.",
   tag="ux"),

 dict(n=71, area="Layout", title="<code>\"VAPPS\".title()</code> is <code>Vapps</code>",
   symptom="The vApps view was headed <em>Vapps</em>.",
   cause="Pane headings were derived by title-casing the palette's uppercase plural. That is right for "
         "every type whose name is a word, and wrong for the one that is a product name.",
   fix="An optional <code>heading</code> on the type descriptor, used when present. Only vApps needs one; "
       "everything else still gets title case for free.",
   why="Small, but it is the kind of thing that makes a tool look like it was generated rather than "
       "written — and the descriptor is the one place a fix like this reaches all six surfaces.",
   tag="ux"),

 dict(n=72, area="Explorer", title="vCLS agents crowding out the machines you deployed",
   symptom="Every cluster carries two or three vCLS VMs. In a six-VM lab they are a third of the tree; on "
           "a real cluster they sit in the middle of the alphabet between things you care about.",
   cause="They are ordinary VirtualMachine objects, so nothing distinguished them.",
   fix="<code>config.managedBy</code>, added to the property set: a vCLS VM reports "
       "<code>(\"VirtualCenter\", \"vcls-entity\")</code> and EAM appliances report their own extension. "
       "Anything with an owner is infrastructure and is hidden in Hosts &amp; Clusters — and only there, "
       "so VMs &amp; Folders still shows everything and they stay reachable.",
   why="The tempting shortcut was matching a <code>vCLS-</code> name prefix. That breaks on a renamed "
       "agent and, worse, hides a workload VM that happens to be named that way. The supported signal was "
       "one property away, and confirmed against the real vCenter before being used. The cluster page says "
       "<em>2 agent VMs hidden</em> rather than quietly reporting a smaller number than vCenter does.",
   tag="design"),

 dict(n=73, area="Explorer", title="Everything under a cluster looked equally important",
   symptom="Hosts, resource pools, vApps and VMs sat in one flat list under the cluster, with nothing to "
           "say the hosts are the machines and the rest runs on them.",
   fix="Everything under a cluster is indented one step, and everything that is not a host takes a second. "
       "A drawn rule was tried first and removed: with the indent doing the work it was a second signal "
       "for the same thing.",
   cause="A tree conveys rank through nesting, and these genuinely are siblings — nesting the VMs under a "
         "host would restore the very lie removed in issue 70.",
   why="Textual indents only by nesting, so the indent lives in the label instead. That keeps the tree "
       "structurally honest — a VM's parent is still the cluster — while showing the relationship the "
       "operator actually has in mind. The first attempt still read wrong: a cluster's row opens with an "
       "expand arrow, which fills exactly the two cells its children are indented by, so the hosts' text "
       "landed level with the cluster's and looked like its siblings. Nesting you can only see by counting "
       "arrows is not nesting.",
   tag="ux"),

 dict(n=74, area="Explorer", title="The cluster and its root pool are the same object",
   symptom="Every cluster showed a resource pool called <em>Resources</em> beneath it. Asked whether that "
           "was the default pool: it is — <code>Ctrl+Y</code> gives <code>resgroup-10</code>, and the "
           "cluster's own <code>resourcePool</code> is <code>resgroup-10</code>.",
   cause="Root pools are ordinary <code>ResourcePool</code> objects, so the tree showed them like any "
         "other. vCenter's own inventory hides them, which is why they look wrong here.",
   fix="Hidden when the pool's parent is the compute resource rather than another pool. A pool somebody "
       "created is parented by a pool, so it still appears — including one named <em>Resources</em>, "
       "which a name match would have swallowed.",
   why="Hidden in the tree only. Filtering it out of the inventory rows would have broken "
       "<code>sync</code> and <code>deploy</code>: the root pool is a legitimate placement target and is "
       "the one they auto-select on a cluster with no other pools. Checked by dry-running a sync plan "
       "afterwards, which still resolves <em>pool Resources</em> — the kind of coupling that only shows up "
       "if you look for it.",
   tag="design"),

 dict(n=75, area="Templates", title="A checkbox column that nothing could tick",
   symptom="The catalog drew a <code>[ ]</code> gutter on every row, so it plainly offered multi-select — "
           "and no key ticked it. Syncing four templates meant four trips through the same dialog.",
   cause="The gutter was rendered as static text when the screen was a viewer, and stayed that way once it "
         "gained actions. The same defect as the footer that advertised six unbound keys: the interface "
         "promising something the code never did.",
   fix="<kbd>Space</kbd> ticks and advances, <kbd>A</kbd> selects all or clears when all are already "
       "selected. <kbd>S</kbd> and <kbd>F</kbd> apply to the selection, or to the row under the cursor when "
       "nothing is selected, so the single-template case still needs no selecting. One confirmation covers "
       "the batch and <em>names</em> every template in it — &ldquo;3 templates&rdquo; is not something you "
       "can check.",
   why="Selection is keyed by template name rather than row index. The table is rebuilt on every tick while "
       "a transfer runs, so an index-based selection would drift under the very operation it was chosen "
       "for. Each template still gets its own background job and its own bar, which is what made the batch "
       "worth having: they run together and you can walk away from all of them.",
   tag="ux"),

 dict(n=76, area="Textual", title="A test that proved the key was bound, not that it worked",
   symptom="Left-arrow on a host or a VM crashed the app: "
           "<code>AttributeError: 'ObjectTree' object has no attribute 'get_node_line'</code>.",
   cause="<code>action_collapse_or_ascend</code> moved the cursor with "
         "<code>self.cursor_line = self.get_node_line(node.parent)</code>. Textual has no such method — the "
         "API is <code>move_cursor(node)</code>. The branch only runs on a node that cannot collapse, "
         "which is every leaf, so it fired the moment anyone pressed left on a VM.",
   fix="<code>self.move_cursor(node.parent)</code>. A node's line index is meaningless while its branch is "
       "collapsed anyway.",
   why="Issue 16 added these bindings because the footer advertised arrow keys that did nothing, and the "
       "test written then asserted the bindings <em>existed</em>. They did. The handler behind one of them "
       "had never been executed by anything. The replacement drives the tree with a pilot — right, left, "
       "up, down and space across branches and leaves — and it was checked the honest way: reintroduce the "
       "bug, watch the test fail with the reported error, restore the fix, watch it pass.",
   tag="caught-by-test"),

 dict(n=77, area="Design", title="Type tags became icons, without stranding anyone",
   symptom="Every row in the explorer carried a three-letter tag — <code>vm</code>, <code>h</code>, "
           "<code>cl</code> — which is four cells of text doing a job an icon does better.",
   fix="A Nerd Font glyph per object type, with the tags kept as a fallback on "
       "<kbd>F10</kbd> → <em>Settings</em>. Both forms are exactly four cells wide, so the tree does not "
       "reflow when the setting changes.",
   cause="The tags were written before there was any notion of what a type <em>looks</em> like; the "
         "descriptor had a label and a plural and nothing visual.",
   why="The glyphs come from the Font Awesome block, U+F000–U+F2FF, and a test enforces that range. It is "
       "the one part of Nerd Fonts that has survived every release since v1 — the Material Design icons "
       "most people reach for first were renumbered wholesale between v2 and v3, so a glyph chosen from "
       "there is a box for anyone on the other side of that split. The fallback is coloured rather than "
       "plain, so type is still conveyed when the font cannot help, and the snapshot suite renders the "
       "explorer both ways: a fallback nobody looks at is a fallback that rots.",
   tag="design"),

 dict(n=78, area="Config", title="Settings that save themselves",
   symptom="Two behaviours were hard-coded that a reasonable person could want either way: Nerd Font icons, "
           "and hiding vCLS agents in Hosts &amp; Clusters.",
   fix="<kbd>F10</kbd> opens a settings screen. Toggles write straight through to the same encrypted store "
       "as environments and templates, and the screen previews the icon row as you switch it.",
   cause="Both started as decisions made in code because there was only one screen that cared.",
   why="No OK button: a settings screen with one is a settings screen you can lose changes in. The app "
       "reads the settings once at start and screens ask the app, rather than decrypting the config on "
       "every repaint — the same rule the inventory cache follows.",
   tag="feature"),

 dict(n=79, area="Layout", title="Children lined up with their own parents",
   symptom="Inside a folder, its contents sat at the same indent as the folder — and expandable rows sat "
           "two cells right of leaf rows at the same depth, so siblings did not line up either.",
   cause="Textual draws the expand arrow <em>inside</em> the row. A branch's label therefore starts two "
         "cells further right than a leaf's at the same depth, and since the depth indent is also two, a "
         "child's label landed exactly where its parent's did.",
   fix="Pad the leaves by two, rather than indenting the children. One change fixes both symptoms: every "
       "row at a depth starts in the same column, and every child sits two cells right of its parent.",
   why="The cluster branch had been patched for this specifically — hosts pushed out one step — which "
       "treated a general defect as a local one and left every other branch wrong. The general rule "
       "replaced that patch, and the cluster keeps only the extra step that means <em>runs on these</em>.",
   tag="ux"),

 dict(n=80, area="Design", title="Icons in one view are a decoration; icons in every view are a language",
   symptom="Type icons landed in the explorer tree only. Everywhere else — flat lists, the search palette, "
           "object pages — a type was still named in words or not at all.",
   fix="The same marker on every surface: tree rows, list pane titles, palette group headers and rows, and "
       "the object page title. The palette earns it most, being the one place several types share a list.",
   cause="The tree was where the tags had lived, so it was where the icons replaced them.",
   why="Both forms stay four cells wide and both honour the <kbd>F10</kbd> setting, so the whole app "
       "switches together — a surface that ignored the setting would be worse than one that never had "
       "icons. The snapshot suite renders the explorer in both modes for that reason.",
   tag="design"),

 dict(n=81, area="Inventory", title="Four ways to lose objects that are plainly there",
   symptom="Against a production vCenter with a real folder structure: storage showed three bare "
           "datastores instead of four folders and a datastore cluster, networks showed a flat list "
           "instead of folders with switches inside, vApps were absent from Hosts&nbsp;&amp;&nbsp;Clusters "
           "entirely, and the vApps that did show in VMs&nbsp;&amp;&nbsp;Folders were empty. Easy to "
           "mistake for the account's permissions; it was all ours.",
   cause="Four separate bugs the lab could not expose, because the lab has no folders, no datastore "
         "cluster and no vApps. <strong>(1)</strong> The hierarchy table had no folder→folder edge, so a "
         "nested folder was invisible. <strong>(2)</strong> <code>vim.StoragePod</code> had no type at "
         "all. <strong>(3)</strong> vApps hang off a cluster's root pool — which had just been hidden — "
         "and hiding a node orphaned its children. <strong>(4)</strong> A vApp's VMs sit at a folder path, "
         "so no path-based rule could ever place them inside it.",
   fix="A <code>pod</code> type; folder→folder in every lens; hidden nodes re-parent their children; and "
       "vApp membership read from the vApp's own <code>vm</code> list. Distributed portgroups also moved "
       "under their switch, which the path cannot express because a DVPG shares its folder with the switch.",
   why="Two of these only appeared once the others were fixed, which is the useful part. Hiding the root "
       "pool was correct on the lab and quietly deleted nine vApps here. And the re-parenting was "
       "<em>order-dependent</em>: rows arrive sorted by name, so <em>Admin Storages</em> was parented "
       "before <em>datastore</em> had even been seen and marked hidden — exactly one folder vanished, "
       "which reads like an RBAC problem rather than a bug. Building the hidden set in its own pass is the "
       "whole fix, and the test says why.",
   tag="caught-in-production"),

 dict(n=82, area="Inventory", title="A subclass is not a separate view",
   symptom="Once datastore clusters were drawn, <em>DatastoreCluster-SSD</em> appeared twice under the "
           "same folder — once as a cluster and once as a folder — each with the same four datastores.",
   cause="<code>vim.StoragePod</code> subclasses <code>vim.Folder</code>, so the folder view hands it back "
         "too.",
   fix="Filter it out of the folder rows, exactly as vApps are already filtered out of resource pools.",
   why="The identical trap had already been hit and solved once, for <code>VirtualApp</code> and "
       "<code>ResourcePool</code>, and the comment explaining it was three lines above the new bug. "
       "vSphere has several of these pairs; a view on a base type always returns the subclasses.",
   tag="vsphere"),

 dict(n=83, area="Performance", title="Two seconds of frozen UI, one round trip at a time",
   symptom="Opening the vSAN datastore hung the TUI for a couple of seconds with no indication anything "
           "was happening.",
   cause="The page asked each VM for its hardware separately. Measured on the production vCenter: "
         "<strong>38 ms per VM</strong> — trivial once, and 2.0 s across the 52 VMs on that datastore. "
         "Exactly the rule this project was built around, broken in the one place it was easiest to miss: "
         "a loop over rows that already looked like data.",
   fix="A scoped collector — <code>collect_for(objects, props)</code> — that reads those specific objects "
       "in one call: <strong>0.10 s</strong> for the same 52 VMs. The container-view collector answers "
       "&ldquo;every VM in the vCenter&rdquo;; a detail page needs &ldquo;these fifty-two&rdquo;.",
   why="The page is also built off the UI thread now and says <em>reading vsanDatastore …</em> while it "
       "does. Both were needed: fast is not the same as responsive, and any page can be slow on a big "
       "enough vCenter. Numbers came from measuring before touching anything — the guess would have been "
       "the disk enumeration, which was innocent.",
   tag="performance"),

 dict(n=84, area="Detail pages", title="Pages that listed objects but could not open them",
   symptom="A vApp page named its VMs; a datastore page named the VMs stored on it; neither could take you "
           "to one. The datastore-cluster page showed nothing at all.",
   cause="A detail pane is a rendered block of text, not a widget tree, so its rows cannot be selected. "
         "And <code>pod</code> had a type but no page behind it.",
   fix="<kbd>v</kbd> offers whatever the page lists as a chooser — one key per entry, the same pattern as "
       "<kbd>Ctrl+Y</kbd> — and opens it. Datastore clusters gained a real page: capacity, Storage DRS "
       "settings decoded, and each member datastore with its own usage bar.",
   why="Rebuilding every page as a table would have been the obvious alternative and a much larger change "
       "for the same result. <kbd>←</kbd> now goes back everywhere too, alongside <kbd>esc</kbd> and "
       "<kbd>q</kbd>: it is what the arrow already meant in the tree.",
   tag="ux"),

 dict(n=85, area="Detail pages", title="Facts that were counted but not named",
   symptom="A datastore said <em>hosts: 4</em> and stopped there. The vSAN datastore showed no vSAN "
           "settings at all. A portgroup ran the network name straight into the connection state — "
           "<code>Segment-Lab-Admin-Netdisconnected</code> — and shouted <em>← this network</em> on every "
           "row.",
   fix="Hosts are listed by name with their mount state. vSAN reports architecture (ESA or OSA), "
       "auto-claim, checksum and per-host disk groups. Portgroup columns are measured from the data, and "
       "the marker is gone — dimming the other NICs already says which one matters.",
   cause="Each was written when the lab had one host, no vSAN and short names, where a count and a "
         "fixed-width column both look fine.",
   why="Deduplication and compression are named as <em>unavailable</em> rather than omitted or invented: "
       "they are only reported by the vSAN Management API, a separate endpoint this tool does not speak. "
       "Also fixed here: hostnames were shortened by splitting on the first dot, which turned "
       "<code>10.0.0.50</code> into <code>172</code> on a vCenter whose hosts are addresses.",
   tag="ux"),

 dict(n=86, area="Explorer", title="Nine open vApps buried the cluster",
   symptom="On a vCenter running nine vApps, opening Hosts &amp; Clusters showed forty-odd member VMs "
           "before the first ordinary VM in the cluster.",
   fix="vApps start collapsed in that lens only.",
   cause="Every branch was expanded on build, which is right for hosts and pools and wrong for a container "
         "holding five VMs you did not ask about.",
   why="They stay expanded in VMs &amp; Folders, where containers <em>are</em> the organising principle. "
       "The lab has one vApp with two VMs, so this only became visible on a real environment — the same "
       "reason the folder and datastore-cluster gaps went unnoticed.",
   tag="ux"),

 dict(n=87, area="Storage", title="A percentage that was red for doing nothing wrong",
   symptom="A 50 GB VM with one thick disk reported "
           "<code>storage █████████░ 96%  102 / 106 GB provisioned</code>. Most VMs looked alarming; "
           "inside the guest the root filesystem was 12% full.",
   cause="The bar was <code>committed / (committed + uncommitted)</code>. That is not usage — it is how "
         "much of a VM's <em>possible</em> allocation is already allocated, which for any "
         "thick-provisioned VM is ~100% by definition. Worse, on vSAN the committed side includes every "
         "replica the storage policy requires, so a 50 GB disk legitimately consumes 102 GB and the "
         "arithmetic quietly compared two different things.",
   fix="Report the three quantities separately and name them: <em>provisioned</em> (what the guest sees), "
       "<em>on datastore</em> with the multiplier spelled out, and <em>thin headroom</em>. The only bar "
       "left is guest filesystem usage from VMware Tools, which is the one percentage that is real.",
   why="For zBox-136 the page now reads <code>50.0 GB</code> configured, <code>102.4 GB</code> on "
       "datastore, <code>2.05× — vSAN Default Storage Policy keeps 2 copies</code>, and "
       "<code>/ 17% · 7.0 GB used of 40.9 GB</code>. Every number is still there; each one now says what "
       "it is. A ratio of two quantities that measure different things is not a metric, however "
       "confidently it renders.",
   tag="design"),

 dict(n=88, area="Storage", title="Storage policy lives on a different endpoint entirely",
   symptom="Nothing in the tool could say why a 50 GB disk consumed 102 GB, because it could not see the "
           "policy that decided it.",
   cause="SPBM is not part of the vSphere API surface the rest of the tool speaks — it answers on "
         "<code>/pbm/sdk</code>, with its own service instance.",
   fix="A lazily-established PBM connection, cached per session, reporting the policy name and its rules: "
       "<code>vSAN Default Storage Policy · FTT=1 · 2 copies</code>. Absent SPBM is never an error — "
       "plenty of accounts cannot reach it — and both the CLI and the TUI show it.",
   why="Two bugs of my own on the way, both invisible: the cache published a <code>None</code> sentinel "
       "<em>before</em> the handshake finished, so a concurrent reader saw failure; and pyVmomi's request "
       "context is <strong>thread-local</strong>, so a stub armed during the handshake failed once the "
       "page moved to a worker thread. Both surfaced as the policy row silently not being there — the "
       "failure mode that looks exactly like a permissions problem.",
   tag="vsphere"),

 dict(n=89, area="Testing", title="The test stubbed out the very method that went missing",
   symptom="<kbd>e</kbd> on a datastore: <code>cannot read this object: 'DetailScreen' object has no "
           "attribute '_disk_line'</code>.",
   cause="The method was lost while the storage code was being reworked. It is reachable only by pressing "
         "a key on one page — and the test covering exactly that path did "
         "<code>screen._disk_line = lambda …</code>, so it exercised a fake and passed while the real one "
         "did not exist.",
   fix="Restore the method; stop stubbing it. The test now fakes only the <em>data source</em> and renders "
       "through every real code path, asserting the disk sizes and datastore names come out. Verified the "
       "honest way: delete the method again, watch the test fail, put it back.",
   why="This is the third variation of the same mistake — a binding test that checked keys were bound "
       "rather than that they worked (issue 76), a footer test that trusted the footer (issue 54), and now "
       "a rendering test that mocked the renderer. So it also got a structural guard: a test that parses "
       "every screen class and checks each <code>self.foo(...)</code> call resolves. That catches the whole "
       "family — code reachable only by pressing something — rather than this one instance.",
   tag="caught-by-test"),

 dict(n=90, area="Refactoring", title="A blind replace put the same methods in two classes",
   symptom="The new guard immediately failed on code that had never been run: "
           "<code>ConsoleScreen._children()</code>, <code>ConsoleScreen._cluster_vms_rows()</code>, "
           "<code>ConsoleScreen._say()</code>.",
   cause="The child-picker methods were inserted by matching <code>def action_copy_menu</code> — which "
         "two classes define. Python's <code>str.replace</code> replaces every occurrence, so "
         "<code>ConsoleScreen</code> silently gained a copy that calls three methods it does not have.",
   fix="Removed from <code>ConsoleScreen</code> by parsing the file and deleting those exact function "
       "nodes — after a regex attempt duplicated two whole classes and had to be thrown away.",
   why="Dead code that would crash if it were ever reachable, and nothing would have found it: no key "
       "opens it, no test touches it. Written down because the guard earned its place within a minute of "
       "existing, on a bug nobody had reported.",
   tag="caught-by-test"),

 dict(n=91, area="UX", title="A spinner that did not spin",
   symptom="Slow panes showed <code>⠿ reading vsanDatastore …</code> — one frame of a braille spinner, "
           "printed once and never advanced. A frozen spinner is worse than none: it says the thing that "
           "is supposed to indicate life has itself stopped.",
   cause="The glyph was a character in a string. Nothing was animating it, because nothing was redrawing "
         "it.",
   fix="Textual's <code>Widget.loading</code> reactive, pointed at a Rich "
       "<code>Spinner</code> through <code>App.get_loading_widget()</code> — one override, every loading "
       "pane in the app: object pages, the alarm pane, the first read of the task pane, host services.",
   why="Checked before writing any: Textual ships 42 widgets, exactly two of them loading-related "
       "(<code>LoadingIndicator</code>, <code>ProgressBar</code>), and <code>LoadingIndicator</code> does "
       "not use Rich's spinner — it draws five dots and animates their <em>colour</em> through a gradient. "
       "That is invisible without colour and unverifiable in a text snapshot: ten frames of it produced one "
       "distinct line. Rich's spinner advances a <em>character</em>, so it reads as motion anywhere and a "
       "test can prove it — twelve screenshots during a real load capture seven distinct braille frames. "
       "The widget is twelve lines and follows Textual's own documented pattern for animating a Rich "
       "renderable: a <code>Static</code> returning it from <code>render()</code> plus "
       "<code>auto_refresh</code>.",
   tag="ux"),

 dict(n=92, area="CLI", title="The CLI waited in silence too",
   symptom="Reading an OVF descriptor, resolving placement before a sync, and every power or reconfigure "
           "operation blocked with no output at all. The transfer had a progress bar; everything leading "
           "up to it had nothing.",
   cause="A progress bar needs a total to divide by. These waits have none, so they got nothing instead.",
   fix="<code>render.working()</code> — <code>rich.console.status</code> driving the same "
       "<code>rich.spinner.Spinner</code> the TUI shows in its loading panes, so one animation means one "
       "idea on both surfaces. Applied to descriptor reads, sync planning, and — through the single "
       "function they all funnel through — every bulk operation, so a verb added later cannot "
       "accidentally wait in silence.",
   why="Silent under <code>--json</code> and <code>--quiet</code>: a status line writes to stdout and "
       "would land in the middle of a payload someone is piping into jq. Transfers keep their bar, because "
       "a bar is strictly better when there is something to count. Verified in a real terminal rather than "
       "captured output — the live region is erased on completion, so a pipe shows nothing; under "
       "<code>script</code> the log carries six distinct braille frames.",
   tag="ux"),

 dict(n=93, area="Docs", title="Screenshots that rendered the icons as boxes",
   symptom="Every SVG in the published artifacts showed the object-type glyphs as empty rectangles.",
   cause="Textual writes <code>font-family: Fira Code, monospace</code> into every SVG it exports. Fira "
         "Code has no Nerd Font glyphs, so the icons fell back to whatever the reader happened to have — "
         "which for almost everyone is nothing.",
   fix="Subset a patched font to the 157 glyphs these screenshots actually use and embed it as a data URI, "
       "then repoint the exports at it. 2.2 MB of font becomes 8 KB of base64 that travels with the page.",
   why="A CDN was not an option — the artifact CSP blocks external font requests — and requiring readers to "
       "install a font to read documentation is not a fix. Checking it on the machine that authored it "
       "would have proved nothing, which is exactly the trap: the font was already installed there.",
   tag="ux"),

 dict(n=94, area="Docs", title="A fixture too small to show the product",
   symptom="Documentation screenshots came from a seven-VM lab with no folders, no datastore cluster and "
           "one vApp — so the features found on a real vCenter had nothing to appear in.",
   cause="The fixture grew as the first screens needed it and was never revisited once the tool outgrew it.",
   fix="Rebuilt after a service-provider vCenter: nested storage and network folders, a datastore cluster, "
       "two distributed switches, three vApps holding their VMs, and workloads under a strict "
       "<code>site-environment-role-index</code> convention.",
   why="Thirteen tests failed on the change, every one of them asserting a fixture <em>name</em> rather "
       "than behaviour — so they were rewritten to derive their subject from the inventory. A test that "
       "breaks when the sample data changes was testing the sample data.",
   tag="caught-by-test"),

 dict(n=95, area="Layout", title="Free text in the middle of a row cannot have a width",
   symptom="Alarm timestamps on an object page did not line up. A short name left a gap before the date; "
           "<em>High pNic error rate detected. Check the host&#x27;s vSAN performance view for details</em> "
           "ran straight into it with no space at all.",
   cause="The row was severity, then the alarm name padded to a guessed 42 cells, then the date. An alarm "
         "name is arbitrary prose written by whoever defined the alarm — there is no width that fits it.",
   fix="Reorder: severity, timestamp, then the name. Everything with a knowable width comes first, and the "
       "one column that cannot be measured runs to the end of the line where nothing follows it.",
   why="The general rule this is the fourth instance of — the connection manager's usernames, the task "
       "pane's columns, the portgroup name running into its connection state. Padding is only safe for "
       "values whose length you control; for anything else the fix is position, not a bigger number.",
   tag="ux"),

 dict(n=96, area="vSAN", title="A host at 22% that is nearly out of room",
   symptom="The vSAN page reported capacity per host and stopped there, which hides the number that "
           "actually bites.",
   cause="Host-level usage averages away the distribution. A rebuild or a resync targets a "
         "<em>disk</em>, so one device at 90% beside neighbours at 30% refuses writes long before the host "
         "figure looks like anything.",
   fix="Per-host disk balance: a usage bar, the disk-group and device counts, the spread from emptiest to "
       "fullest capacity device, and the gap between them — green under 15 points, amber to 30, red beyond, "
       "which is where vSAN health raises it.",
   why="<code>QueryPhysicalVsanDisks</code> answers for the whole cluster from any one host, so this is a "
       "single call however many hosts there are; the node UUIDs that attribute each disk to a host come "
       "from one batched property read rather than an attribute access each. Cache devices are excluded — "
       "they have no capacity to balance. On the production cluster all four hosts sit around 22–24% used "
       "with roughly 17 points between their emptiest and fullest disk.",
   tag="feature"),

 dict(n=98, area="vSAN", title="The disk group is the layer that was missing",
   symptom="Per-host balance answered <em>is this host even</em> but not <em>where</em> the unevenness "
           "sits. A host at 22% with one group at 29% and another at 19% is a different situation from "
           "four groups all at 22%, and both looked identical.",
   fix="Each host's groups indented beneath it with the same bar, disk count and spread — fullest first, "
       "because that is the one that runs out.",
   cause="Only the host layer was collected. The link was already in the data: every capacity disk names "
         "its cache device in <code>ssdUuid</code>, and a cache device's own uuid matches it, so one pass "
         "builds both layers from the same single query.",
   why="Labelling them took two attempts. The obvious choice is the cache device, which is what vCenter "
       "names a group by — but four identical drives in a host share a model <em>and</em> a serial suffix, "
       "so shortening the device name printed <code>4100000001</code> against two different groups. The "
       "group uuid is the only identifier guaranteed unique, so that is what reaches the screen.",
   tag="feature"),

 dict(n=97, area="TUI", title="The mouse could select but not open",
   symptom="Clicking a row moved the cursor, as expected. Double-clicking it did nothing — the gesture "
           "that means <em>open</em> in every file manager and in the vSphere client itself was unbound.",
   cause="Keyboard navigation was built first and the click path was never finished. Textual moves the "
         "cursor on a single click by itself, so the omission was invisible: clicking always <em>looked</em> "
         "like it worked.",
   fix="<code>on_click</code> checks <code>event.chain</code> — Textual counts the clicks — and runs the "
       "same action <kbd>Enter</kbd> runs. The explorer tree, every flat list, and the connection manager, "
       "where two clicks connect.",
   why="Driven with real double-clicks in the test rather than asserting a handler exists, because a "
       "binding test proved nothing the last time (issue 76). It also asserts a <em>single</em> click does "
       "not open anything: making the first click act would be worse than the bug.",
   tag="ux"),

 dict(n=100, area="Layout", title="Where a keyboard hint goes decides how the table lays out",
   symptom="Adding <em>b expands the groups</em> to the disk-balance table wrapped every row on the page.",
   cause="It went in the row label first. That column is <em>measured</em> from its longest entry, so a "
         "thirty-character hint widened it for every row in the section and pushed the rest off the edge. "
         "Moved to the header row it merely overflowed a line that was already budgeted to the pane.",
   fix="The block heading — <code>VSAN   b expands the disk groups</code> — which is free-width and part "
       "of no column. The same place the VM list has always put its own hint.",
   why="Two wrong homes for one string, both of which rendered without an error. Worth recording because "
       "the measured-label-column trap is invisible until a long value meets it, and the page has three "
       "different kinds of row that all look alike in the source.",
   tag="ux"),

 dict(n=101, area="vSAN", title="Twenty rows of disk group before the VM list",
   symptom="With four hosts of four groups each, the balance table pushed everything else off the page.",
   fix="Groups collapse by default and <kbd>b</kbd> reveals them, indented under their host — the same "
       "gesture <kbd>e</kbd> already provides for per-VM disks on the same page. The bar caps at twenty "
       "cells rather than thirty; past that it stops telling you more and starts crowding the figures.",
   cause="The drill-down was built before it had a volume problem.",
   why="The width is not a constant: it is derived from the terminal size Textual reports — the same value "
       "<code>tput cols</code> would give, refreshed on resize — minus the panes and columns around it, "
       "and the optional columns are dropped before the bar is narrowed.",
   tag="ux"),

 dict(n=102, area="UX", title="A hint in a heading is not an affordance",
   symptom="With the disk groups collapsed, nothing on the page suggested they existed. The heading said "
           "<em>b expands the disk groups</em> and it was missed entirely.",
   cause="The hint sat where the reader was not looking. Rows are what you scan; a heading is what you "
         "skip once you know which section you are in — and the rows themselves gave no sign that anything "
         "was behind them.",
   fix="A disclosure triangle on each row that opens — <code>▸</code> collapsed, <code>▾</code> open, the "
       "same glyphs the explorer tree uses — on the host rows and on the VM rows that <kbd>e</kbd> opens. "
       "The key in the heading is now coloured amber like every other key in the app, which meant letting "
       "a section heading be styled text rather than a plain string.",
   why="A hint tells you a key exists somewhere; a triangle tells you <em>this line</em> has more behind "
       "it. Only the second one is visible at the moment you are deciding whether to look.",
   tag="ux"),

 dict(n=103, area="UX", title="One convention for shortcuts that are not on the bottom bar",
   symptom="Inline hints were written eight different ways — <em>press a to add an OVA</em>, "
           "<em>a adds a template</em>, <em>— ^E</em>, <em>F force-syncs</em>, <em>R reads them</em>. "
           "None of them looked like a key, so none of them read as one.",
   fix="<code>[b to expand disk groups]</code> everywhere: brackets and prose muted, the key itself in the "
       "same amber every footer uses, from one helper. Applied to both section headings on the datastore "
       "page and to every status line that names a key.",
   cause="Each was written where it was needed, in whatever phrasing fitted the sentence.",
   why="The brackets are the working part. Without them a hint runs into the heading beside it and reads "
       "as prose — which is exactly how the first version of the disk-group hint went unnoticed. Keys on "
       "the bottom bar keep their own format; this is for the ones that are not there.",
   tag="ux"),

 dict(n=104, area="Layout", title="Sizing to the terminal when the widget knew the answer",
   symptom="Bars and tables were sized from the terminal width minus a hardcoded 45 — the actions pane, "
           "two borders and a scrollbar. Measured against the real widget it was one cell short at every "
           "terminal size, and the balance table overran the pane by two cells at 100 columns.",
   cause="The constant duplicated <code>style.tcss</code> in Python. Textual takes the terminal size from "
         "the driver — <code>shutil.get_terminal_size()</code>, which is <code>TIOCGWINSZ</code> with "
         "<code>COLUMNS</code> taking precedence, refreshed on <code>SIGWINCH</code> — and then lays the "
         "stylesheet out on top of it. Re-deriving the result by subtraction is guessing at work already "
         "done.",
   fix="<code>content_width()</code> asks the widget: <code>query_one(\"#info\").size.width</code>. The "
       "arithmetic survives only as a fallback for the window before the first layout, when the widget "
       "genuinely has no size — and the page now builds in a worker <em>after</em> mount, so that window "
       "is almost never hit.",
   why="Two further overheads were missing from the row budget and only measurement found them: the "
       "section renderer indents a blank-label row by three cells, and the trailing column was six wide "
       "rather than seven. Every one of these was a number I had reasoned about instead of printing.",
   tag="performance"),

 dict(n=105, area="Settings", title="One bar width cannot serve 80x24 and an ultrawide",
   symptom="Bars were sized from the space available, which is right for the pane in front of you "
           "and wrong as a policy: an operator on a 80x24 serial console and one on a 240-column "
           "ultrawide want different pictures, and neither wants the other's.",
   cause="Auto-sizing was a behaviour rather than a choice. There was also no way to pin a width for "
         "the case that motivates fixed layouts — comparing two terminals side by side, or pasting "
         "output into a ticket where a bar that changed size between runs reads as a changed value.",
   fix="<code>auto_bars</code> and <code>bar_width</code> on the stored settings, reachable from F10 "
       "and from <code>config set auto-bars off</code> / <code>config set bar-width 24</code> — the "
       "parity rule applies to settings too. One policy function, <code>theme.bar_cells(available, "
       "settings)</code>, is what every bar on both surfaces calls. The clamp is a field validator, so "
       "a hand-edited config file cannot draw a 900-cell bar.",
   why="A fixed width is a request, not a guarantee: honouring 40 cells in a pane that has 12 wraps "
       "the line, which loses more than the bar was worth. So the pane wins and the F10 preview says "
       "why, rather than showing a number that silently disagrees with the setting above it.",
   tag="ux"),

 dict(n=106, area="Layout", title="What gives way when the line will not fit",
   symptom="Sweeping every detail page at 80, 100, 140 and 200 columns found bar rows overrunning the "
           "pane on five object types — worst at 80 columns, where the guest-filesystem rows ran twelve "
           "cells past the edge and wrapped.",
   cause="Three separate causes, all the same mistake. The reserves beside each bar were estimated "
         "rather than measured and were a cell or two short. Some figures simply do not fit at 80 "
         "columns however small the bar gets. And the action pane took 40 of 80 columns, leaving the "
         "information pane — the reason the page exists — with 38.",
   fix="A measured reserve (<code>bar_cells_for</code> takes the actual longest figures), an explicit "
       "order of sacrifice (<code>fit_figures</code>: the prose goes first, then the bar down to its "
       "floor, and the name column never), and a <code>#actionpane.compact</code> class applied below "
       "90 columns. The 100-column layout the docs are built at is deliberately unchanged.",
   why="The name column is last to give way because a truncated mount path or datastore name is the "
       "one thing on the line that cannot be inferred from the rest of it. After the change every bar "
       "row fits from 80 columns up, verified on both the lab and the production vCenter.",
   tag="layout"),

 dict(n=107, area="Search", title="A live list you could not move through",
   symptom="Ctrl+K matched as you typed, but the arrow keys did nothing: the cursor was always the "
           "first row, Enter always opened that row, and each group stopped at three with a "
           "<code>+51 more</code> line and no way to see them.",
   cause="The pane rendered a list and then had no notion of a selection — the marker was drawn on "
         "<code>_flat[0]</code> because that was the only row it could be drawn on.",
   fix="A real cursor: up/down move it, the row style and the footer follow it, Enter opens it. The "
       "results are one Static rather than a list widget, so scrolling is by line — the line each row "
       "is drawn on is recorded while drawing, which is the only moment it is known — with one line of "
       "slack above so the group header stays visible.",
   why="The expand key had to be a control key, because in this pane every letter is a search term. "
       "Ctrl+E was the obvious choice and is doubly taken: Textual's Input binds it to end-of-line and "
       "wins as the focused widget, and Ctrl+E is the connection manager everywhere else. Ctrl+O "
       "expands the group the cursor is in. Verified by driving real keys — asserting the binding "
       "existed is exactly the test that let a crash through on the tree's left arrow.",
   tag="ux"),

 dict(n=108, area="Search", title="One triangle, two meanings",
   symptom="The first version of the expand affordance put a <code>▸</code> on the "
           "<code>+N more</code> line — in the same column, and the same glyph, as the row cursor.",
   cause="Both are 'there is more here' markers, and both wanted the left gutter.",
   fix="The state marker moved to the end of the group header, where it also carries the count and "
       "the key: <code>VIRTUAL MACHINES 23   ▸ 20 hidden  [^O to expand]</code>, and <code>▾ all 23 "
       "shown  [^O to collapse]</code> once opened. The left gutter belongs to the cursor alone.",
   why="The first attempt put the key only in the footer, and it went unnoticed exactly as the vSAN "
       "heading hint had: the eye is on the group it wants, not on the last line of the pane. So the "
       "bracketed hint goes beside the number it acts on, and only on the group the cursor is in — "
       "printing it on every header would promise a key that does nothing there until you move. It is "
       "no longer repeated in the footer, because the same key twice on one screen reads as two keys. "
       "Expanding a group with nothing hidden is a no-op rather than a marked state, because the "
       "header would otherwise claim something the group cannot be — \"all 3 shown\" on a group that "
       "was never capped. The empty result drops the movement hints for the same reason: offering "
       "\"↑↓ move\" with no list reads as broken rather than empty.",
   tag="layout"),

 dict(n=109, area="Search", title="Nothing to click on, in a pane made of one widget",
   symptom="The mouse did nothing in Ctrl+K: no click selected a row, no double-click opened one.",
   cause="The results are a single <code>Static</code>, so there are no per-row widgets for Textual to "
         "route a click to. Rendering as one block is what makes the grouped layout possible in the "
         "first place, so the answer was not to replace it.",
   fix="Two maps built while drawing — line to row index, line to group tag — and an "
       "<code>on_click</code> that looks up <code>event.y</code>. Single click selects, double click "
       "opens (<code>event.chain &gt;= 2</code>, the same pair as the explorer tree), and clicking a "
       "group header or its <code>+N more</code> line expands it: whatever the key can do here, the "
       "mouse can do.",
   why="Verified while scrolled, because a Static's coordinate space is the whole rendered body rather "
       "than the viewport. Had that been wrong it would have selected the wrong object silently, and "
       "only once a list was long enough to scroll — the sort of bug that never shows up in a demo.",
   tag="ux"),

 dict(n=110, area="Search", title="The click that took the keyboard",
   symptom="With clicking working, the pane became unusable after any click: typing no longer filtered "
           "and the arrows scrolled the results instead of moving the cursor.",
   cause="A scrollable container is focusable, so clicking it moved focus off the Input — and then the "
         "<code>VerticalScroll</code> owned the keyboard, consuming the arrows for its own scrolling "
         "and receiving the keystrokes the search field needed.",
   fix="<code>can_focus = False</code> on the results container. The Input keeps focus for the whole "
       "life of the pane, which is the only correct answer for a pane whose entire purpose is typing.",
   why="Nothing raised. The mouse tests passed and the pane was broken, which is why the test that "
       "pins this clicks <em>and then</em> types and presses an arrow — the sequence a person "
       "performs, rather than each gesture in isolation. Found the same way: by driving it, not by "
       "reading it.",
   tag="correctness"),

 dict(n=111, area="Navigation", title="Pages full of objects you could not open",
   symptom="A detail page names the host a VM runs on, the datastores its disks sit on, the portgroups its "
           "NICs are in — and <kbd>v</kbd> offered none of them. Only five types could open anything at "
           "all, and from a VM there was nothing to open.",
   cause="The chooser was fed a per-type list of whatever rows the page happened to render, written one "
         "type at a time. Types nobody had got to yet returned an empty list, and a page with no list "
         "returned nothing.",
   fix="One resolver, <code>related.related(session, row)</code>, built from two general rules: the "
       "references an object carries, and the containers that name it. Both directions matter, because a "
       "VM records neither its datastores nor its networks — every datastore lists its VMs instead, and so "
       "does every portgroup, so the answer is found by asking them. Reachable from the CLI as "
       "<code>zcli-vsphere related NAME</code>.",
   why="Containment comes from the explorer's own <code>HIERARCHIES</code> table rather than a second copy "
       "of it. Nothing costs a round trip: every reference is already on the row and every target comes "
       "from the per-session cache. A test now asserts no object of any type is a dead end — a page with "
       "nothing to open is where navigation stops and the explorer has to be used instead.",
   tag="ux"),

 dict(n=112, area="Navigation", title="The property name depends on what you are looking for",
   symptom="A host page reached its cluster and its VMs but no datastores, and a switch page reached its "
           "portgroups but not the hosts it spans.",
   cause="The reverse lookup was keyed on the container type alone — datastore means read "
         "<code>vm</code> — but a datastore records both <code>vm</code> and <code>host</code>, and which "
         "one to read depends entirely on what is being looked for. A switch, meanwhile, has no "
         "<code>host</code> property at all: its members are on <code>summary.hostMember</code>.",
   fix="The property travels with the pair, <code>(\"ds\", \"host\")</code>, not with the type. Three "
       "reference shapes are handled rather than one: a managed object, a string, and a data object "
       "wrapping one — <code>vim.Datastore.HostMount</code>, where the host is on <code>.key</code> and "
       "there is no <code>_moId</code> to find.",
   why="The demo fixture had to be joined up for any of this to be testable — its member lists were "
       "<code>[None] * count</code>, enough to render a number and never to follow. It now derives the "
       "edges from what it already states, and carries real <code>vim.VirtualDisk</code> objects, because "
       "the pages that read a disk select with <code>isinstance</code> and a duck-typed stand-in is "
       "invisible to them.",
   tag="correctness"),

 dict(n=113, area="Testing", title="A blind snapshot update accepted a broken page",
   symptom="Wiring the fixture's references made the datastore page raise — a mount record is not a host "
           "reference — and <code>--snapshot-update</code> recorded the error page as the expected output. "
           "The suite went green over a page that was crashing.",
   cause="Updating snapshots after a change is routine; doing it without reading what changed makes the "
         "test agree with whatever the code now does, which is the opposite of what it is for.",
   fix="Snapshots deleted and regenerated from a verified state, then grepped for the error strings a "
       "failed block renders. The rule for this project: read the page before accepting its snapshot, and "
       "never update snapshots in the same step as changing behaviour.",
   why="Worth writing down because the mistake is invisible — a green suite is exactly what it looks like. "
       "The fixture bug itself was the good kind: a page that reads <code>.key</code> works against every "
       "real vCenter, so only a fixture that matches reality could have caught it.",
   tag="testing"),

 dict(n=114, area="Navigation", title="Filtering costs the one-key shortcut, and should",
   symptom="A host on a busy production cluster has sixty-six related objects. The picker listed all of "
           "them and scrolling to the one you wanted was the only way through.",
   cause="The pane was built for short lists — one key per row, up to thirty-five of them — and the "
         "resolver that fills it now finds everything, not five types' worth.",
   fix="An always-on filter, the same shape as <kbd>Ctrl+K</kbd>: type and the list narrows on name or "
       "path, <code>ds:</code> restricts to one type, and the arrows, <kbd>Enter</kbd> and the mouse keep "
       "working on what is left. Sixty-six rows down to seven by typing <code>ssd</code>.",
   why="The one-key-per-row shortcut had to go. With a live filter every letter is a search term, and a "
       "pane where <kbd>d</kbd> sometimes opens a datastore and sometimes types a <em>d</em> is worse than "
       "one where it always types. <kbd>q</kbd> and the left arrow stopped meaning \"back\" here for the "
       "same reason — a binding that silently dies once a field has focus is worse than no binding, so "
       "escape stands alone and a test now enforces which screens may claim which.",
   tag="ux"),

 dict(n=115, area="Layout", title="Three bugs the filter box uncovered",
   symptom="Adding the field broke the screen three ways: a TypeError from inside Textual on open, a hint "
           "line rendered <em>below</em> the modal border, and a hint clipped mid-word at "
           "<code>esc close</code>.",
   cause="<code>self.query = \"\"</code> shadowed <code>Screen.query</code> — the DOM lookup every widget "
         "on the screen goes through. The modal is auto-height with a percentage cap, and an auto-height "
         "child inside it takes the space it wants and pushes the last sibling out of the frame. And the "
         "hint was 75 cells in a pane with 72.",
   fix="Renamed to <code>filter_text</code>, with a test that no screen assigns over a Screen method; the "
       "list cap computed in Python from the one number that decides it, since CSS could not express it; "
       "and the hint shortened to fit what the modal actually has.",
   why="The same session also found a latent bug from the resize work: the debounced rebuild is on a "
       "timer, and a page left during the wait leaves the timer holding a screen whose widgets are gone. "
       "It only appeared when two tests ran in the same session — the worst way to find out, and the "
       "reason the guard is now pinned by a test of its own.",
   tag="correctness"),

 dict(n=116, area="Search", title="A filter about the objects, not about where they live",
   symptom="The new picker filter matched the inventory path as well as the name, so typing "
           "<code>vm</code> selected every object in a datacenter with a <code>/vm</code> folder above it, "
           "and <code>network</code> selected a whole tree.",
   cause="Convenience, added without checking what the rest of the app does. Every other filter — the "
         "palette, the list views, <code>--filter</code> on the CLI — goes through each type's "
         "<code>search_fields</code>, and not one of them names <code>path</code>.",
   fix="Name only, matching the established rule. A VM additionally matches its IP address and guest "
       "hostname, which are properties of the object rather than its location, and are how an operator "
       "actually looks a VM up.",
   why="Pinned twice: a test asserts no type has <code>path</code> among its search fields, and another "
       "types a folder name that no object is called into the picker and expects nothing back. The first "
       "catches the rule being broken anywhere; the second catches this particular pane, which filters an "
       "in-memory list rather than going through the shared path.",
   tag="ux"),

 dict(n=117, area="Search", title="Searching by MAC, without making every session pay for it",
   symptom="A MAC address is what a switch port or a DHCP lease gives you, and nothing in the tool could "
           "turn one into a VM.",
   cause="MAC addresses are not on the collected row. They live inside "
         "<code>config.hardware.device</code>, which no list view fetches — the device array for every VM "
         "is a large payload, and adding it to the VM property set would make every session pay for it.",
   fix="A MAC index built on the first MAC-shaped query and cached for the session: one "
       "<code>RetrievePropertiesEx</code>, measured at 0.22&nbsp;s for 77 VMs and 168 NICs against "
       "production, then 1&nbsp;ms per search. The trigger is narrow — colons and hyphens stripped, what "
       "is left must be hex and at least four digits — so <code>ssd</code> and <code>esxi11</code> never "
       "reach it.",
   why="A dot is deliberately not a separator. Accepting one makes <code>10.60.20.41</code> look like a "
       "MAC, since it is all digits once the dots are gone, and an IP address is the other thing an "
       "operator types into that box. Cisco's <code>0050.5691.2e92</code> notation loses out, which is the "
       "right trade in a tool where IP searches are constant. All four filters — palette, list views, "
       "<code>--filter</code> on both listing and power commands, and the related-objects pane — now go "
       "through one function, so <code>vm list --filter X</code> and <code>vm off --filter X</code> cannot "
       "select different sets.",
   tag="performance"),

 dict(n=118, area="Testing", title="A fixture cache that answered nothing, quietly",
   symptom="MAC search worked against both real vCenters and found nothing at all on the demo fixture, "
           "with no error to explain why.",
   cause="<code>DemoSession.cached</code> ignored the builder it was passed and returned rows by type tag "
         "only. The MAC index is not a type, so it got an empty list — and an empty index is "
         "indistinguishable from an inventory with no NICs.",
   fix="The fixture cache now runs the builder for any key it has no rows for, which is what the real "
       "session does. The demo also serves the one unscoped collector call this needs, and refuses the "
       "rest with <code>NotImplementedError</code> rather than returning empty rows — a view reaching "
       "that method is a bug, and silence would hide it.",
   why="Its NICs carry mixed MACs rather than sequential ones. A column of "
       "<code>00:50:56:00:00:01</code>, <code>:02</code>, <code>:03</code> reads as a fixture, and the "
       "screenshots in this book are meant to look like a vCenter. Workloads also report a "
       "<code>zpod.lab</code> guest domain that appears in no VM name, which is what makes a "
       "hostname-only match demonstrable at all.",
   tag="testing"),

 dict(n=119, area="Audit", title="What an audit for leftovers actually found",
   symptom="Asked to remove anything that no longer made sense, rather than leave two known "
           "leftovers alone. The sweep found sixteen — twelve dead symbols, a command removed from one "
           "surface and left on the other, and three config keys documenting behaviour that never "
           "existed.",
   cause="Every one is the residue of a change that stopped one step short. A helper superseded but not "
         "deleted; a feature pulled from the TUI and not the CLI; a config key whose consumer was "
         "rewritten around it.",
   fix="Removed: <code>render.summary_for</code>, <code>ops.mark_as_template</code> (the importer calls "
       "<code>MarkAsTemplate</code> directly), <code>ops.suspend</code>, <code>errors.PrivilegeError</code> "
       "(never raised), <code>objects._host_name</code>, <code>widgets.set_right</code> and "
       "<code>set_hints</code>, <code>theme.BG</code>, <code>theme.OUTLINE</code>, <code>ovf.NS</code>, "
       "<code>vsphere.ROOTS</code>, <code>related.flat</code>, and an unreachable "
       "<code>return</code> left in the demo session. <code>theme.fine_bar</code> went too — same "
       "arithmetic as <code>bar_text</code>, called by nothing, and kept alive by a test, which now "
       "covers the implementation the app really uses.",
   why="<code>vm suspend</code> was the interesting one: removed from the TUI as never used in practice, "
       "still on the CLI. The parity tests compare <em>types</em>, not verbs, so nothing noticed for "
       "weeks. There is now a test asserting it is absent from both — and <code>vapp suspend</code> stays, "
       "because suspending a vApp is an ordered operation over its members and nobody asked for that.",
   tag="testing"),

 dict(n=120, area="Audit", title="Two bugs the audit found that were mine, from this week",
   symptom="Two tests flaked in full runs, roughly one in four, and never in isolation.",
   cause="Both were shared state I had introduced. The usage-bar width is a module-level value on "
         "<code>objects</code>, because a <code>Column.get</code> takes only a row — so whatever rendered "
         "last owned it, and the CLI's table renderer, which sizes bars from the terminal, runs in the "
         "same process as the TUI in a test session. Separately, the initial layout arrives as a resize "
         "event, so the debounced resize rebuild fired on every page open: two builds per page, the "
         "second re-reading performance counters.",
   fix="A list view now sets the bar width from its own column widths before reading a cell, and a "
       "resize only rebuilds when the width actually changed since the last build. Both pinned by tests "
       "that assert the behaviour rather than the timing: render a wide CLI table, then check the TUI "
       "resets it; count builds across one open.",
   why="The flakes were the symptom, not the bug. A page building twice is a wasted round trip on every "
       "open in production, where no test is watching — and in six consecutive full runs after the fix, "
       "nothing flaked.",
   tag="correctness"),

 dict(n=121, area="Testing", title="Config that documents behaviour it does not have",
   symptom="<code>tests/live.toml</code> said <em>every object the suite creates goes in this folder</em> "
           "and <em>the suite refuses to run if it would exceed these</em>. Neither key was read by "
           "anything.",
   cause="Both statements were true when written and stopped being true when the code around them "
         "changed. A config file is documentation that looks executable, which is exactly why it goes "
         "stale silently.",
   fix="Eleven unread keys deleted, including <code>prefix</code> from the allow-list — a guard whose "
       "value can be edited from a config file is not a guard, so it lives in code. What survives as "
       "prose is stated as prose. A test now cross-checks every key in both files against what the tests "
       "actually read, and it caught the eleven when they briefly reappeared.",
   why="The remaining test-object naming is derived, never configured: one constant, "
       "<code>zcli-vsphere-test</code>, that the run prefix, the folder names, the tag names and "
       "<code>assert_ours()</code> all come from.",
   tag="testing"),

 dict(n=122, area="Parity", title="The parity rule was only ever checked for types",
   symptom="The TUI could put a host into maintenance mode and the CLI could not. Nothing failed, because "
           "the parity tests ask whether a <em>type</em> is reachable on both surfaces, never whether what "
           "you can do to one is.",
   cause="Verbs cannot be matched by name across the two surfaces: a button says <em>power on</em> and a "
         "command says <code>vm on</code>, a button says <em>destroy</em> and a command says "
         "<code>vm rm</code>. So no automated comparison existed, and the check was left to whoever "
         "remembered.",
   fix="<code>host maint enter|exit</code> added, calling the same <code>ops.maintenance</code> the TUI now "
       "calls — the TUI drove the task itself, so the two could have drifted even once the command "
       "existed. And an explicit <code>ACTION_TO_COMMAND</code> table, written out rather than guessed at: "
       "a new TUI action with no entry fails the suite, as does an entry pointing at a command that has "
       "been removed.",
   why="Only in that direction, and that is now the rule rather than half of one — see issue 175. Seven "
       "mutating VM commands and most of the vApp group have no TUI action, and no longer count as debt: "
       "an operation that wants a form, a confirm and a page to report on is a different thing from a "
       "flag on a command you already run in a loop.",
   tag="testing"),

 dict(n=123, area="Sessions", title="The session expires while you are reading the screen",
   symptom="A TUI left open came back to <code>(vim.fault.NotAuthenticated) The session is not "
           "authenticated</code> on the next thing the operator touched, with the page reporting it as "
           "<em>cannot read this object</em>.",
   cause="vCenter closes an idle session after thirty minutes by default. The TUI holds one connection for "
         "its whole life and never pings, so a window left open over lunch is a dead session — and every "
         "managed object handed out before it died fails with it.",
   fix="Prevention and recovery, because either alone is wrong. A daemon thread calls "
       "<code>CurrentTime</code> every ten minutes, well inside the timeout, so the failure does not "
       "happen; and <code>Session.recover()</code> takes the session back if it dies anyway — killed "
       "server-side, or a vCenter restart. The batched read paths retry once, and the detail page, which "
       "is the one place that reads managed objects directly, rebuilds once after recovering.",
   why="It logs in on the <em>existing stub</em> rather than opening a new connection. A fresh "
       "<code>SmartConnect</code> hands back a new one, leaving every object already handed out — the "
       "<code>obj</code> on every cached row, the one the open page is holding — bound to the dead "
       "connection and still failing. Verified against the lab by logging out, watching an object raise "
       "the operator's exact fault, logging back in on the same stub, and reading that same object again. "
       "That is now a live test.",
   tag="correctness"),

 dict(n=124, area="Testing", title="A fixture that lags the interface fails everything at once",
   symptom="Adding <code>keep_alive()</code> to the session broke 48 tests in one go: the app calls it on "
           "mount, and the demo fixture had no such method.",
   cause="Third time. <code>collect_for</code> made the datastore page raise on the demo alone, and "
         "<code>keep_alive</code> took out every TUI test. Both were found by running the suite rather "
         "than by anything checking, which is luck standing in for a guard.",
   fix="A test comparing the two interfaces: every public method on <code>Session</code> must exist on "
       "<code>DemoSession</code>. It found a third gap immediately — <code>by_path</code>, which "
       "<code>inventory.resolve</code> uses for path and glob lookups, so resolving either simply found "
       "nothing on the fixture.",
   why="A glob is what scopes a destructive command to a folder, so the gap was in the one place that "
       "matters most and had never been exercised. The fixture now implements it with the same rule the "
       "real session uses.",
   tag="testing"),

 dict(n=125, area="Templates", title="A catalog that could sync a template but not use one",
   symptom="The Template Manager put templates on a vCenter and stopped there. Deploying one meant finding "
           "it in the explorer, or dropping to the CLI — a different screen for the same thought.",
   cause="The TUI's only deploy was an action on a template's own detail page, and it asked for a name and "
         "nothing else: no placement, no network map, no properties. Everything else went into the CLI's "
         "<code>vm deploy</code>, which has all of it.",
   fix="<kbd>D</kbd> in the catalog screen. A picker of the templates <em>present on this environment</em> "
       "— reusing the related-objects pane, so it filters as you type and takes the mouse — then one "
       "scrollable form: name, cluster, datastore, folder, a target portgroup per NIC the template "
       "carries, and every OVF property pre-answered from the catalog. It calls the same "
       "<code>_deploy_one</code> the CLI does.",
   why="Placement is chosen from what the vCenter actually has, not typed, so a datastore name cannot be "
       "misspelled into a failure five minutes later. Properties come from the catalog first and the "
       "template second — the catalog is where an operator recorded what the value should be, which is the "
       "whole reason for keeping one. Verified by deploying for real against the lab and checking the VM "
       "landed on the right network with the typed values, then destroying it.",
   tag="ux"),

 dict(n=126, area="Correctness", title="Two things the deploy wizard exposed",
   symptom="A freshly deployed VM had an empty inventory path everywhere it appeared. And the property "
           "sheet printed <code>guestinfo.password</code> in clear text.",
   cause="Paths are indexed across the whole inventory in two batched calls and cached; "
         "<code>invalidate()</code> dropped the row caches and left that index alone, so an object created "
         "afterwards was simply not in it. The password was an ordinary Input because nothing had "
         "displayed one before.",
   fix="<code>invalidate()</code> clears the path index too — anything that changed the inventory has "
       "invalidated it, and it rebuilds lazily. Any property whose key says password renders as dots.",
   why="The CLI's dry run already masked these, so the TUI would have been the one surface that printed a "
       "password — on a screen that gets read over shoulders and pasted into tickets. Both were found by "
       "running the real thing rather than by reading it: the empty path showed up in the verification "
       "output, the password in the screenshot taken for this book.",
   tag="correctness"),

 dict(n=127, area="Templates", title="A refusal with nothing to press",
   symptom="Syncing on a production vCenter reported <em>zbox-13.6: several datastores — choose one</em> "
           "and stopped. There was no way to choose one, so on any environment with more than one "
           "datastore the Template Manager could not sync at all.",
   cause="<code>build_plan</code> auto-selects placement only where there is exactly one candidate and "
         "refuses otherwise. That is the right refusal — which of twelve datastores a template lands on "
         "is not a decision a tool should make — but the TUI printed it as an error and went no further. "
         "The CLI has <code>--datastore</code>; the TUI had nothing.",
   fix="The refusal became a question. A placement form — cluster, datastore, folder, each a list of what "
       "this vCenter actually has — carrying vCenter's own words for why it appeared, so it reads as a "
       "consequence of pressing sync rather than a step someone added. Answer it and the plan is rebuilt "
       "with those choices; escape cancels and says so.",
   why="Asked once for the whole batch, not once per template: five templates going to one vCenter is one "
       "decision, and nobody spreads a batch across five datastores on purpose. Verified against the "
       "production vCenter that reported the original error — the question appears, listing its twelve "
       "datastores, and answering it produces a plan. Nothing was synced there: the check stops at the "
       "confirm dialog, which is where anything would start.",
   tag="ux"),

 dict(n=128, area="Placement", title="Placement is one question, not three independent ones",
   symptom="Cycling a field with the arrows is fine for three options and useless for twelve. Worse, the "
           "three fields were independent: any datastore could be picked for any cluster, including ones "
           "those hosts cannot see.",
   cause="The form was built from what the vCenter has, rather than from what the chosen compute target "
         "can reach. On a service-provider vCenter those are different lists — one host here sees nine of "
         "twelve datastores — so the form could offer a clone that fails at the end of the copy.",
   fix="Compute is chosen first, from the explorer tree itself rather than a flat list: a cluster, a host, "
       "a resource pool or a vApp, with the shape those have. Datastores and portgroups are then re-offered "
       "from what that target can reach — a union over its hosts' own <code>datastore</code> and "
       "<code>network</code> properties, which the collector already fetched. Every other field opens the "
       "same picker the rest of the app uses, so twelve datastores are filtered by typing rather than "
       "stepped through.",
   why="It is the explorer, not a copy of it — same lenses, same parenting rules, same search — because a "
       "second tree is a second thing to keep in step. Enter selects instead of opening, so the pane title "
       "and the footer both say so; borrowing a screen and leaving its footer lying is worse than not "
       "borrowing it. Verified against the production vCenter: choosing a host narrowed twelve datastores "
       "to nine.",
   tag="ux"),

 dict(n=129, area="Testing", title="Dead code that stopped being dead",
   symptom="<code>KeyHints.set_hints</code> was deleted in the leftover audit as referenced only where it "
           "was defined. Two tasks later the compute picker needed exactly it.",
   cause="Nothing was wrong with the deletion — it was genuinely unused — but "
         "<em>unused today</em> and <em>wrong</em> are different findings, and an audit can only see the "
         "first.",
   fix="Re-added, with the caller that justifies it and a docstring naming the case: a screen borrowed for "
       "a different job has to correct what its footer promises.",
   why="Worth writing down because the alternative reading — that the audit was too aggressive — is the "
       "wrong lesson. Deleting it cost one minute to restore; keeping it would have left a reader guessing "
       "which of two similar setters to call. The rule holds: remove what nothing uses, and add it back "
       "with a caller when something does.",
   tag="testing"),

 dict(n=130, area="Placement", title="Borrowing a whole screen to answer one field",
   symptom="Choosing compute pushed the entire explorer — header, detail pane, its own footer — over the "
           "form that had asked the question. It covered everything, so picking a target read as the app "
           "restarting rather than as answering a field, and nothing visibly confirmed a selection had "
           "been made.",
   cause="Reuse taken one step too far. Sharing the tree's <em>logic</em> was right; inheriting the whole "
         "screen brought its chrome, its bindings and its full-window presence along with it.",
   fix="A modal tree of just the four types that are legal here — clusters, with their hosts, pools and "
       "vApps beneath. No datastores to scroll past, no VMs, no folders. The root pool is left out because "
       "it <em>is</em> the cluster, and dropping it alone would have stranded the vApps under it, so its "
       "children are re-pointed at the cluster.",
   why="The arrow-key cycling went at the same time. It was fine at three options, useless at twelve, and "
       "it made the arrows mean something different in this form than everywhere else in the app. Enter "
       "opens a list and that is the only way a value changes — one gesture, and the field says "
       "<em>N to choose from</em> so it is obvious there is one.",
   tag="ux"),

 dict(n=131, area="Templates", title="The template folder was assumed, and shown as plumbing",
   symptom="Sync put templates in the configured folder without asking, and that folder usually does not "
           "exist yet. Where a folder <em>was</em> shown, it was the full inventory path.",
   cause="The folder came from <code>template_folder_for()</code> and never reached the form. And the "
         "field displayed what it means rather than what it is: a clone is placed by path, so the path "
         "was on screen.",
   fix="The configured folder is offered first, preselected, and marked <code>(created)</code> so nobody "
       "has to work out that it is about to be made — without losing the folders that already exist. The "
       "field shows the folder <em>name</em> and keeps the path as its value; where two folders share a "
       "name in different branches, just enough of the path is shown to tell them apart.",
   why="A default that cannot be seen or changed is a decision made on the operator's behalf. A default "
       "that is visible, preselected and labelled is the same decision, offered.",
   tag="ux"),

 dict(n=132, area="Testing", title="Fixtures captured from real vCenters, anonymised",
   symptom="Every test ran against a hand-written fixture, which only ever contains what somebody thought "
           "to put in it: one cluster, one datastore, tidy folders. The bugs were in the shapes nobody "
           "invented.",
   cause="Realistic topologies cannot be written convincingly by hand. A cluster whose hosts reach nine of "
         "twelve datastores, thirty-six portgroups across two switches, nine vApps, folders three deep, "
         "and forty VMs whose parent folder the account is not permitted to see — that last one is why a "
         "provider vCenter looked half-empty in the explorer months ago.",
   fix="<code>tools/capture.py</code> reads an environment and writes its structure as JSON, anonymised: "
       "names become <code>HostSystem01</code>, <code>VirtualApp03</code>, VMs get a city prefix, and "
       "paths are rebuilt from the parent chain rather than by matching strings. Four environments "
       "captured; the three nested lab ones keep their own names by permission, the provider vCenter "
       "keeps nothing. A test asserts that.",
   why="Only vSphere's four inventory root folders survive renaming — <code>vm</code>, <code>host</code>, "
       "<code>network</code>, <code>datastore</code> — because <code>folder_root()</code> reads the second "
       "path component and renaming them silently breaks every lens. The reachability test that motivated "
       "the placement work now runs against the environment where it is actually true: twelve datastores, "
       "and a host that sees nine.",
   tag="testing"),

 dict(n=133, area="Correctness", title="Shadowing Textual, again",
   symptom="A form field failed to render with <em>invalid value for display (received None, expected "
           "'block' or 'none')</em> — a CSS error, from inside Textual, for a list of folder names.",
   cause="<code>self.display = [...]</code> on a widget. <code>display</code> is Textual's own visibility "
         "property. The same mistake as <code>self.query</code> on a screen two days earlier, and the "
         "guard written for that one did not catch it: it checked screens rather than widgets, and only "
         "callables rather than properties.",
   fix="Renamed to <code>labels</code>, and the guard widened to every Screen <em>and</em> Widget in the "
       "package, over everything the base classes define — properties and reactives included — with an "
       "explicit allow-list of the names Textual means to be assigned.",
   why="Written down because the first guard felt sufficient when it was written. A rule that only covers "
       "the instance that prompted it is a rule that will be relearned; the widened version was tested by "
       "reintroducing the bug and watching it fail.",
   tag="correctness"),

 dict(n=134, area="Templates", title="The sync form asked where, but not onto which network",
   symptom="Placement gained compute, datastore and folder, and stopped there. An OVF declares the "
           "networks its NICs expect, and <code>build_plan</code> refuses with <em>no network chosen "
           "for …</em> when nothing matches by name — the same dead end the datastore question had, on a "
           "vCenter with thirty-four candidates.",
   cause="Two refusals, one of them handled. The form reopened for <em>choose one</em> and not for "
         "<em>no network chosen</em>, so a template whose declared network does not exist by that name "
         "could not be synced from the TUI at all.",
   fix="A field per network the batch declares, filtered by the chosen compute like the datastores are, "
       "and defaulting to an exact name match where one exists — the same default build_plan applies, "
       "made visible and changeable. Both refusals now reopen the form.",
   why="Uplink portgroups are excluded everywhere a network can be picked. A switch's uplink carries the "
       "physical NICs and cannot hold a VM, but vCenter lists it beside the real ones — and one of them "
       "here is named <code>dvUplink_dc4438</code>, which no name rule would catch. It is read from "
       "<code>config.uplink</code> instead.",
   tag="ux"),

 dict(n=135, area="Layout", title="Nine popups, nine slightly different popups",
   symptom="Every modal had grown its own padding, title style, footer wording and max height. Side by "
           "side the differences were visible, and a pane that looks unlike its neighbour makes a reader "
           "stop to ask whether it is a different kind of thing.",
   cause="Each pane was written by hand as it was needed, and none of them were wrong on their own.",
   fix="One skeleton — header with the title, padding, content, padding, footer of shortcuts — as CSS "
       "classes every modal now carries, with width and height left per-pane because a confirm and a "
       "property sheet need different room. Footers go through one helper, so the key is always the same "
       "colour in the same position, and in one order: the action the pane exists for, then how to move, "
       "then escape last.",
   why="The user's rule, and it is now a standing one for every terminal app built here: define the "
       "skeleton once and derive the panes from it, because panes written by hand drift. The keymap "
       "itself is the next piece of this and is still outstanding — the keys are inconsistent between "
       "screens and that needs reviewing as one table rather than per screen.",
   tag="ux"),

 dict(n=136, area="Correctness", title="A &quot;no-op safety&quot; edit that was neither",
   symptom="A live test failed with <code>KeyError: '_kind'</code>: distributed portgroups stopped being "
           "recognised as distributed portgroups.",
   cause="An edit made while adding the uplink flag, commented as a no-op, re-indented "
         "<code>row[\"_kind\"] = \"dvpg\"</code> by four spaces — placing it after a "
         "<code>continue</code>, where it could never run. Every DVPG then came back with no kind at all.",
   fix="One line put back where it belongs.",
   why="Worth recording for where it was caught. The unit suite passed throughout, because the demo "
       "fixture sets <code>_kind</code> itself and never exercises the enrichment; only the live tier, "
       "reading a real vCenter, noticed. It is the argument for keeping that tier fast enough to run on "
       "every change — nine tests, 2 seconds.",
   tag="caught-by-test"),

 dict(n=137, area="Shortcuts", title="Sixteen keys that meant two things",
   symptom="<code>e</code> was <em>edit</em> on two screens and <em>reset a VM</em> on a third. "
           "<code>d</code> deleted a catalog entry and destroyed a virtual machine. <code>o</code> opened "
           "a browser and powered a VM off. Twenty-two keys carried more than one meaning.",
   cause="Bindings were added a screen at a time, each reasonable on its own. Nothing compared them, so "
         "the collisions were invisible until someone wrote them all down — and the first attempt at "
         "writing them down, from memory, found only fourteen.",
   fix="Four kinds of key and nothing else: navigation identical everywhere, a handful of global keys, "
       "<code>a</code>/<code>e</code>/<code>d</code> only where a screen manages a catalog, and every "
       "operation behind <code>x</code>. Nothing that changes a vSphere object has its own key any more — "
       "power on, reset, destroy, maintenance, sync, deploy and service control all live in one pane that "
       "filters as you type. Inside it each action keeps a letter, so the accelerator survives and the "
       "reflex does not.",
   why="A test now groups every binding in the package by key and fails if one acquires a second meaning. "
       "It found three more while the overhaul was being written — <code>Ctrl+Y</code> under two names, "
       "<code>Esc</code> as both back and clear-filter, <code>←</code> as both back and \"narrower\" — "
       "and one of my own methods shadowing Textual's <code>action_back</code>.",
   tag="ux"),

 dict(n=138, area="Shortcuts", title="A view bar, because digits taught nobody anything",
   symptom="Views were reachable by <code>1</code>–<code>9</code> and by nothing else. Fast once learned, "
           "and impossible to learn from a screen that never mentioned them.",
   cause="The footer listed <em>8 alarms</em> and <em>9 tasks</em> on two screens out of ten, which is "
         "the sort of hint that reads as noise until the day you need it.",
   fix="A bar across the top naming every view with the current one lit, and <kbd>Tab</kbd> to walk it. "
       "The digits still work.",
   why="<kbd>Tab</kbd> had to be claimed by each view screen individually: Textual's Screen binds it to "
       "focus-next and a screen binding beats an app one, so the first version moved one view and "
       "stopped. Also gone: pausing the task pane, which nobody does and which leaves a live-looking pane "
       "showing stale state.",
   tag="ux"),

 dict(n=139, area="Layout", title="A menu the width of the terminal",
   symptom="The actions pane inherited the full screen width, so ten short labels were spread across two "
           "hundred columns. It read as a screen rather than as a menu.",
   cause="The shared pane skeleton deliberately leaves width per-pane, and this one was added without "
         "setting it — so it took the default, which is everything.",
   fix="<code>width: auto</code>, which needs the children to be auto as well: a Static claiming 100% of "
       "an auto-width parent has nothing to resolve against. Forty-two cells for a VM, forty-five for a "
       "host, and identical at 90 or 160 columns because the width comes from the content.",
   why="The detail page still lists what can be done to an object, and those letters now only work inside "
       "the pane — so its title reads <em>Actions · x</em>. A panel showing keys that do nothing where "
       "they are shown is the same lie a footer advertising an unbound key tells, and that one has been "
       "caught four times already.",
   tag="ux"),

 dict(n=140, area="Inventory", title="A resource pool page that showed nothing",
   symptom="Opening a resource pool showed its name and an empty page. Which is accurate: the type "
           "collected four properties, and none of them was the pool's configuration.",
   cause="Pools were treated as a container to walk through rather than an object to look at. Nothing "
         "asked vCenter for the allocations, so nothing could show them.",
   fix="The type now collects <code>config.cpuAllocation</code>, <code>config.memoryAllocation</code> and "
       "the matching runtime usage. The page shows shares, reservation, whether it is expandable, the "
       "limit and what is drawn against it, plus the pools, vApps and VMs inside — and the list view "
       "gained CPU limit, memory limit and shares columns.",
   why="Two traps in the units. Allocations arrive in MHz and MB while runtime memory arrives in bytes, "
       "so the conversion lives in one place rather than at each call site. And vSphere spells "
       "<em>no limit</em> as <code>-1</code>: printing that is printing the wire format, so it reads "
       "<em>unlimited</em>, with an unset reservation reading <em>none</em> rather than <em>0 MHz</em>.",
   tag="ux"),

 dict(n=141, area="Parity", title="Resource pools had no CLI at all",
   symptom="The TUI has listed pools in the explorer since it existed. <code>zcli-vsphere pool</code> "
           "did not exist — <em>No such command</em>.",
   cause="The parity test asks whether a type with a <code>list</code> command is reachable in the TUI. "
         "Pools had no list command on either side, so the check had nothing to compare and said nothing.",
   fix="A <code>pool</code> group with <code>list</code> and <code>info</code>, built from the same "
       "helpers every other type uses, showing the same two allocation blocks the TUI page does. A test "
       "now names the type rather than inferring it.",
   why="Found while adding the detail page, by running the CLI to compare the two surfaces. A rule that "
       "only checks what it can infer will keep missing the cases where both sides are empty.",
   tag="testing"),

 dict(n=142, area="Inventory", title="A pool page as detailed as the client it replaces",
   symptom="The first pass showed shares, reservation, limit and usage. The H5 client shows what is "
           "<em>spoken for</em> and what the guests are actually doing, and an operator comparing the two "
           "would notice the difference immediately.",
   cause="Only half the available properties were collected. <code>summary.quickStats</code> and the "
         "reservation figures on <code>runtime.cpu</code> were left on the table.",
   fix="Shares, floor, ceiling, configured size, reserved against unreserved, usage, demand, consumed by "
       "guests versus by hosts — in the order the client reads them. Ballooning and swapping appear only "
       "when the host has started taking memory back, which is the one time they matter.",
   why="<code>expandable</code> is now a box — <code>[x]</code> beside the reservation it changes, the "
       "same glyph the settings screen and the environment form use. It is the difference between a "
       "guarantee and a preference, and reading it as a word three columns from the number was the "
       "wrong emphasis. The glyph carries the state rather than colour, which is why this app has never "
       "used Textual's own checkbox.",
   tag="ux"),

 dict(n=143, area="Layout", title="A column that truncated with the room to spare",
   symptom="Datastore names were cut off in the Storage view on a two-hundred-column terminal. The "
           "provider vCenter names its local stores <code>storageLocal_10.0.0.51</code> — twenty-six "
           "characters against a column declaring twenty.",
   cause="Column widths are declared per type as data, which is right for numbers and wrong for names: "
         "the number was chosen once against one environment and every environment since has been asked "
         "to fit it.",
   fix="A <code>fit</code> flag on the column, set for every NAME column on every type. Both surfaces "
       "size those to their widest value — <code>width=None</code> is how DataTable and Rich are told to "
       "measure — and the declared width survives as documentation of the minimum it was designed "
       "around.",
   why="Names are the column an operator reads. The same rule the detail pages already follow — measure "
       "what you control, and let free text be last — arriving in the table views a hundred issues "
       "later. The claim made here that the numbers beside them gain nothing from measuring did not "
       "survive being checked; see issue 144.",
   tag="ux"),

 dict(n=144, area="Layout", title="Columns that declared a width they did not need",
   symptom="Asked why the other columns were not measured too, since Textual does it for free. The "
           "answer given was that they would jitter as rows were filtered, and it was wrong: the drawn "
           "column positions with twelve datastores (longest name twenty-six) and filtered to one "
           "(longest ten) were identical — <code>NAME 2, TYPE 30, CAPACITY 39, FREE 51, USED 63</code>. "
           "Textual holds the width it established.",
   cause="A plausible mechanism asserted instead of measured. Nothing had ever drawn the same table at "
         "two row counts and compared.",
   fix="Every column in a list view is measured against the rows it is about to show, and bounded: a "
       "name may pass its declared width up to forty cells, everything else may only shrink below it, "
       "and a bar is not measured at all because its cell count is what the cell rendering was computed "
       "from. One helper decides all three, so no view can acquire a private sizing rule.",
   why="Both bounds were earned by rendering against the provider rather than by reasoning. Unbounded "
       "measuring is the same bug in a new place: the first attempt let every column take what it "
       "wanted, and a trunk portgroup's VLAN list — five ranges, twenty-two characters — took every "
       "one of those cells and pushed the switch name off the row. Bounded, the same terminal shows every "
       "column at a hundred cells wide, names complete. The CLI keeps its declared numbers, because "
       "there the bar is the terminal minus the fixed columns and there would be nothing left to "
       "subtract; the measurement fixed a bug there too, since that subtraction had been using a fitted "
       "column's declared width rather than the width it renders at.",
   tag="ux"),

 dict(n=145, area="Layout", title="A bar drawn at whatever the last table decided",
   symptom="Two snapshot tests failed together and passed individually. The Ctrl+K palette drew a host's "
           "CPU bar at a different width depending on whether the Storage view had been opened first.",
   cause="How many cells a usage bar may draw into is a module-level value, because a "
         "<code>Column.get</code> takes only a row — width is a property of the terminal, not of the "
         "object. Every table sets it before rendering; the palette renders three columns through the "
         "same descriptors and never set it, so it inherited the last table's answer and its "
         "sixteen-cell field chopped the result mid-bar.",
   fix="The palette states its own width: its sixteen-cell field, minus the five the trailing "
       "percentage takes. Asserted rather than snapshotted, because a snapshot of one screen cannot see "
       "what another screen left behind.",
   why="Found only because reordering the snapshot tests put a bar-drawing view in front of the palette "
       "for the first time. Third bug this project has caught through tests that pass alone and fail "
       "together, and all three were shared mutable state.",
   tag="bug"),

 dict(n=146, area="Testing", title="Snapshot tests asserting the wrong screen",
   symptom="<code>test_vm_list</code> snapshotted the Hosts view, <code>test_host_list</code> "
           "snapshotted Networks, <code>test_datastore_list</code> snapshotted the explorer, and "
           "<code>test_explorer_vms_and_folders</code> snapshotted the VM list. All four passed.",
   cause="They press digits, and the keymap overhaul inserted the explorer at <code>1</code> and moved "
         "every view along by one. A snapshot test compares a screen against itself, so a test pointed "
         "at the wrong screen goes on passing — it just stops guarding the screen it is named after.",
   fix="Repointed at the right keys, and the explorer one at <code>V</code>, its lens key, rather than "
       "at <code>Tab</code>, which the view bar had claimed.",
   why="The failure mode of a snapshot suite is not a false alarm, it is silence. Four of thirty-one "
       "were guarding nothing, and the only reason it surfaced is that this change altered the widths "
       "on screens the names had already stopped matching.",
   tag="test"),

 dict(n=147, area="Layout", title="A cluster's VM names, cut at twenty-five",
   symptom="Opening a cluster showed <code>vcfinstaller.vcf910latest.z</code> where the pane had room "
           "for the whole name.",
   cause="A slice: <code>name[:25]</code>, padded to twenty-six. The same defect the list views had, "
         "in the one place that had not been looked at, because a detail row is written by hand rather "
         "than driven by a column descriptor.",
   fix="The name is measured against the names in the cluster and bounded at forty. Where the pane "
       "cannot hold every column the columns give way from the right instead — the host, then the "
       "memory, then the vCPU count — so at a hundred cells the row is a full name and an IP.",
   why="Which column yields is a judgement, not an accident: the per-host table above already answers "
       "where load is, and what an operator arrives at a cluster knowing is a name. Ranking the columns "
       "once, in the code, is what lets the same block work at eighty cells and at two hundred.",
   tag="ux"),

 dict(n=148, area="Storage", title="A storage policy as a sentence nobody read",
   symptom="<code>vSAN Default Storage Policy · FTT=1 · 2 copies</code> — one grey line in which the "
           "policy's name and the rules it enforces looked like the same kind of thing.",
   cause="<code>Policy.summary()</code> joined everything with a separator and the page printed it. "
         "Worse, the arithmetic behind it assumed mirroring: replicas are FTT+1 only under RAID-1, and "
         "the provider vCenter carries erasure-coded policies where FTT=1 costs 1.33× rather than 2×.",
   fix="The rules are chips beside the name — FTT in the accent, the RAID level it implies beside it, "
       "and anything that trades away a guarantee (force-provisioned, checksum off) in the warning "
       "hue. <code>replicaPreference</code> now decides mirroring against erasure coding, and FTT "
       "decides RAID-5 against RAID-6. Stripe width, space reservation, cache reservation, an IOPS "
       "limit and a stretched cluster's site FTT show when they are set and stay silent when they sit "
       "at their default.",
   why="Tested against the eleven policies that vCenter actually holds, rule dictionaries copied "
       "verbatim into the suite. Both surfaces read the same <code>tags()</code>, so the CLI cannot "
       "drift from the pane — it renders them as a second line under the name rather than as chips, "
       "which is the same information in the form each surface can carry.",
   tag="ux"),

 dict(n=149, area="Navigation", title="Three views that were a worse way to see the same rows",
   symptom="The bar carried eight views. VMs, Hosts and vApps were flat lists of exactly the rows the "
           "explorer already shows, with fewer answers on them — no parent, no hierarchy, no context.",
   cause="The flat views were built before the explorer had four lenses. Once it did, they were a "
         "second route to the same objects, and every extra route costs a key, a snapshot, and a place "
         "for behaviour to diverge.",
   fix="Removed, along with the merged clusters-and-hosts tree they shared the bar with. What remains "
       "is the explorer, Networks, Storage, Alarms and Tasks. Networks and Storage stay because their "
       "columns carry what a tree cannot: usage bars, VLANs, uplinks, port counts.",
   why="The digit keys are now derived from the bar rather than written out beside it. They had already "
       "drifted apart once — four snapshot tests were pressing numbers that had moved and passing "
       "against the wrong screens (issue 146) — and deriving them is what makes that impossible rather "
       "than merely fixed. The parity rule was restated to match: a listable type must be reachable by "
       "a numbered view, a dedicated screen, <em>or</em> an explorer hierarchy.",
   tag="ux"),

 dict(n=150, area="Safety", title="A checkbox that led nowhere",
   symptom="Every row in the Networks and Storage lists carried a <code>[ ]</code>, <kbd>Space</kbd> "
           "marked it, and the summary line counted what was marked. Nothing consumed the selection.",
   cause="Multi-select was built for the flat views generally, on the assumption that bulk operations "
         "would follow. For these two types they never should: acting on several datastores or "
         "portgroups at once is not a convenience, it is a way to make one mistake many times.",
   fix="Selection removed from the list views entirely — the gutter, the key, the count. The template "
       "catalog keeps its own, because syncing five templates to an environment is exactly the case "
       "bulk selection exists for and each one is a separate, reversible operation.",
   why="A control that suggests an operation the tool will not perform is worse than no control: it "
       "invites the attempt. Removing it also gave <kbd>Space</kbd> back a single meaning — expand a "
       "tree node — everywhere except the one screen that genuinely selects.",
   tag="ux"),

 dict(n=151, area="Networking", title="A network list that could not say what a network was",
   symptom="Every standard portgroup showed <code>—</code> for VLAN and <code>—</code> for switch. "
           "Uplink portgroups sat in the list as ordinary DVPGs. VLAN 0 — no tagging at all — read as "
           "the id zero. And the rows were one alphabet across every switch in the vCenter.",
   cause="A standard portgroup is defined on each host separately, so nothing on the network object "
         "carries its VLAN; the code only ever read the distributed side. The rest is presentation "
         "that had never been questioned.",
   fix="One batched call for the hosts' network config — 0.13s for four hosts — fills in VLAN and "
       "vSwitch for standard portgroups, and reports <code>mixed</code> where hosts disagree, which is "
       "a real misconfiguration you would otherwise meet as a VM that will not migrate. An uplink says "
       "<code>uplink</code> in the type column, in the warning hue, because it is the one network you "
       "must not place a VM on. VLAN 0 reads <code>untagged</code>. A HOSTS column shows how many hosts "
       "can see it. And the list is grouped by switch.",
   why="<code>untagged</code> rather than <code>none</code> because one of the provider's networks is "
       "itself called <code>none</code>, and a column that can say the same word about two different "
       "things is worse than the zero it replaced. The demo fixture was corrected in the same pass: it "
       "was rendering ports as <code>24/128</code>, a shape no vCenter returns — port usage needs a "
       "per-portgroup <code>FetchDVPorts</code> call — and it had no uplink portgroup at all, so every "
       "screenshot in this book showed a network list that could not exist.",
   tag="ux"),

 dict(n=152, area="Navigation", title="A search you can shape",
   symptom="<kbd>Ctrl+K</kbd> answers <em>take me to that thing</em>, and nothing answered the "
           "other question — <em>show me all of them, like this</em>. Wanting VMs sorted by memory, "
           "or every datastore with its type and free space, meant dropping to the CLI.",
   cause="Every view in the tool was written around one object type and one set of columns chosen in "
         "advance. Nothing let an operator pick the type, the columns and the order themselves.",
   fix="A Search view on <kbd>2</kbd>: every object, filtered live as in Ctrl+K, with three controls "
       "behind <kbd>Ctrl+F</kbd> — which types, which fields, and what it is sorted by. Clicking a "
       "column heading sorts by it, and again reverses. The same three controls arrived on "
       "<code>find</code> as <code>--type</code>, <code>--fields</code> and <code>--sort</code>, "
       "reading the same field table, so the two surfaces cannot drift.",
   why="Fields are only offered once a type is chosen, because objects of different types share no "
       "properties — a CPU column over datastores and VMs is blank for half its rows. Rather than a "
       "key that silently does nothing, the row says what it needs. Three controls behind one key "
       "rather than three keys: the pane's filter is always on, so every letter is a search term, and "
       "<code>Ctrl+T</code>, <code>Ctrl+S</code> and <code>Ctrl+C</code> were already the template "
       "manager, form submit, and Textual's own copy.",
   tag="ux"),

 dict(n=153, area="Sorting", title="Ten before nine, and the empty rows first",
   symptom="Sorting a column of counts put <code>10</code> before <code>9</code>. Reversing a sort "
           "filled the top of the table with the rows that had no value in that field at all.",
   cause="A table cell is text. Sorted as text, <code>10</code> precedes <code>9</code>; and an "
         "empty cell is the smallest string there is, so reversing promotes it.",
   fix="A field sorts on its <code>raw</code> accessor where the descriptor has one, on the number "
       "where the cell is purely numeric, and on the text otherwise — a tuple, so a column holding "
       "both cannot raise. Rows with no value are held out of the sort and appended, in either "
       "direction.",
   why="<em>The ones with nothing there</em> is not what anybody asked to see when they sorted a "
       "table by IP address. A test sorts every offered field of every type against the fixture inventory, "
       "which is the only way to be sure a view the user can point anywhere cannot be pointed at a "
       "TypeError.",
   tag="bug"),

 dict(n=154, area="Consistency", title="One object type, one marker — except in three places",
   symptom="The alarm pane named an object's type as <code>VirtualMachine</code>, truncated to eleven "
           "cells. The new search table wrote <code>vm</code> as bare text. The explorer, the palette and "
           "every picker showed an icon. Three renderings of the same fact.",
   cause="The type marker lived in the tree and was copied outward by hand; anything handed a managed "
         "object rather than a row had no way to reach it, because the mapping from vSphere's class name "
         "back to our tag did not exist.",
   fix="<code>tag_for_vim()</code> — built from the descriptor table itself, so it cannot go stale — and "
       "both surfaces now render through <code>type_marker</code>, the same four cells whether the "
       "operator has a Nerd Font or not.",
   why="Advanced Search moved to the end of the bar and took that name at the same time: it is the view "
       "you go to deliberately, when the question is shaped, rather than one you tab through. Its PATH "
       "column is also the one field exempt from the forty-cell cap — a truncated inventory path is "
       "exactly what that column exists to give you, and being last there is nothing for it to push off "
       "the row.",
   tag="ux"),

 dict(n=155, area="Documentation", title="A keymap the application had stopped agreeing with",
   symptom="The help overlay still listed <kbd>p</kbd> <kbd>o</kbd> <kbd>s</kbd> <kbd>k</kbd> <kbd>c</kbd> "
           "<kbd>m</kbd> <kbd>D</kbd> as keys for the object view, months after every operation moved "
           "behind <kbd>x</kbd>. The published artifact listed <kbd>v</kbd> for related objects, "
           "<kbd>8</kbd> and <kbd>9</kbd> for alarms and tasks, and a numbered view per object type — a "
           "keymap for an application that no longer existed.",
   cause="Three copies of one keymap: the bindings, the overlay, and the artifact's hand-written panel. "
         "Only the first was under test.",
   fix="The artifact renders its key list from the overlay, so there are two copies rather than three "
       "— and a test now holds the overlay to the real bindings, accepting an action's letter as bound "
       "because those live in the action table rather than as Bindings. It caught two more: the "
       "actions-pane letters, and <code>/</code>, which Textual spells <code>slash</code>.",
   why="The same rule the footers have been held to since issue 90, applied to the screen whose entire "
       "job is telling you what the keys are. Documentation that drifts is worse than none: it is "
       "confidently wrong, and it is what a new operator reads first. The audit also swept out what the "
       "removals left behind — dead CSS for a form that no longer exists, an unused metric, an unused "
       "setter, and a test driving a list view nobody can open.",
   tag="test"),

 dict(n=156, area="Storage", title="Three numbers a reader had to relate themselves",
   symptom="<code>configured 88.0 GB · on datastore 43.0 GB · thin headroom 149.8 GB</code>. Three "
           "figures, one of which silently includes every vSAN replica, and no indication of how they "
           "sit against each other. Thin provisioning is exactly the case where they differ, and the "
           "page made the reader do the arithmetic.",
   cause="Each figure had been named correctly and left as a number. Naming a number is not the same as "
         "showing what it means.",
   fix="One axis. A bar filled to what the datastore has actually handed over, then a caret under it "
       "for each of the three values — written, allocated, and what would be owed if every thin disk "
       "filled — with the label beneath its own caret. Labels that would collide drop to the next line, "
       "so the correspondence is always unambiguous.",
   why="The axis is the ceiling rather than the allocation, because a thin disk can cost more than the "
       "guest was promised: at FTT=1 an 88 GB VM can owe 192 GB. The replica factor is stated on its own "
       "line when it exceeds 1.05, naming the policy that causes it. Both surfaces draw it — the CLI "
       "with a dotted track, which survives a pipe and a terminal without colour.",
   tag="ux"),

 dict(n=157, area="vApps", title="A vApp that listed its VMs and said nothing about them",
   symptom="Opening a vApp gave a list of names, vCPU counts and memory sizes. A vApp is deployed as "
           "one thing and read as one thing, and the question it is opened for — which member is "
           "working — was unanswerable from the page.",
   cause="The block was written when a vApp page was a membership list. Everything needed to answer the "
         "question was already in the property set, unused.",
   fix="A CPU and a memory bar per member, from <code>summary.quickStats</code> against "
       "<code>summary.runtime.maxCpuUsage</code> — vCenter's own ceiling, one extra scalar on the list "
       "collect and no second call. Dropped rather than squeezed when the pane is too narrow, the same "
       "way the cluster's per-host table folds.",
   why="Active memory rather than consumed: consumed answers what the host handed over and stays high "
       "long after a guest goes quiet. The fixture was corrected in the same pass — every VM in it "
       "reported the same 42%, which pictures a bar column that answers nothing — and a "
       "<em>members</em> line that counted vApp entity configs was removed, because it needs the live "
       "object and read <code>0</code> above a list of four VMs whenever it could not be had.",
   tag="ux"),

 dict(n=158, area="vApps", title="Consumed memory, where there is room for it",
   symptom="The member table showed CPU and active memory. Consumed — what the host has actually handed "
           "over — was on the VM page and nowhere else, so the gap between the two, which is the "
           "reclaimable memory in that vApp, could only be found one VM at a time.",
   cause="Two bars fitted, so two were drawn. Nobody had asked what a third would cost.",
   fix="Three bars where the pane holds three, two where it does not, none on a narrow one. Consumed is "
       "the column that goes first: it is the steady state, and the pair that answers <em>is this "
       "member working</em> is CPU and active. One more scalar on the list collect "
       "(<code>hostMemoryUsage</code>) and no second call.",
   why="Drawn in a flat colour rather than the usage gradient, the same as on the VM page: a VM "
       "consuming all of its configured memory is normal, and a column that is always red stops meaning "
       "anything. The CLI's fit arithmetic was wrong in two ways while this was being checked — it "
       "asked <code>bar_cells</code> whether three bars would fit, which answers how wide one bar "
       "should be and applies the operator's fixed width, and it divided the room without subtracting "
       "the seven cells each bar's percentage takes. A three-bar row wrapped on a 130-column terminal, "
       "which is how both were found.",
   tag="ux"),

 dict(n=159, area="Storage", title="A ceiling that blamed the disks for the swap file",
   symptom="Asked how a VM with three thin disks totalling 28 GB reaches a 104.4 GB ceiling. The caret "
           "on the axis said <em>104.4 GB if the thin disks fill</em>. It is not what the thin disks "
           "would take: they would take 56 GB.",
   cause="The label named the figure after the only cause I had thought about. vCenter's "
         "<code>uncommitted</code> covers every object the VM can grow into, and for this VM most of it "
         "is the swap file — 48 GB of memory with no reservation — not disk growth at all.",
   fix="The caret says <em>maximum</em>, and a line under the axis gives the arithmetic: "
       "<code>56.0 GB disks (28.0 GB × 2 copies) + 48.0 GB swap + 436 MB other objects = 104.4 GB</code>. "
       "Whatever the decomposition cannot attribute is named rather than dropped, so the terms add up to "
       "the total — a sum that does not add up is a different lie.",
   why="The model was checked against fourteen VMs on a service-provider vCenter before it was written "
       "into the page: disks times the policy's replica factor, plus memory minus reservation while "
       "powered on, predicts the reported figure to within a per-cent or two. It also explains two cases "
       "that look like anomalies — a fully reserved appliance whose maximum equals its disks exactly, "
       "and a powered-off VM whose ceiling drops because vSphere removed the swap object. It also has "
       "a limit, found by rendering it on the lab: on NFS and VMFS vCenter does not count the swap "
       "object in <code>uncommitted</code> at all, so the term is claimed only where the remainder is "
       "large enough to contain it — the first version asserted it everywhere and printed "
       "<em>minus twenty-one gigabytes of other objects</em>.",
   tag="ux"),

 dict(n=160, area="Storage", title="A percentage of the wrong number, and a caret that could not be honest",
   symptom="The bar read <code>5.2 GB  5%</code>. Five per cent of what? Of the maximum — a figure two "
           "thirds of which is a swap file — so the one number an operator wanted, how much of the disk "
           "is written, was the one the line did not give.",
   cause="The axis had been built to hold three values at once, and the percentage inherited its "
         "denominator from the widest of them rather than from the comparison anybody makes.",
   fix="The bar is written against allocated, and both figures sit beside it: "
       "<code>5.2 GB of 56.0 GB  9%</code>. The maximum keeps its line and its arithmetic, and loses "
       "its caret: it is mostly the swap object for any VM with more memory than disk, and a mark on "
       "the axis claimed it was how far the disks could grow.",
   why="The denominator is the allocation <em>as the datastore stores it</em> — 28 GB of disks under "
       "FTT=1 occupy 56 GB — because the numerator is datastore space with every replica in it. "
       "Comparing the two directly would call a full 28 GB VM 200% full. On a datastore that keeps one "
       "copy the two are the same number, and the line reads exactly as asked: written against "
       "allocated. The scale helper this replaced had no callers left and went with it, along with its "
       "tests.",
   tag="ux"),

 dict(n=161, area="Storage", title="Swap is not disk usage",
   symptom="Every figure vSphere reports about a VM's storage folds the swap object in with the disks. "
           "For a nested ESXi host with 28 GB of disk and 48 GB of memory that is most of the number, "
           "so a bar built from any of them answers a question nobody asked.",
   cause="<code>summary.storage</code> totals the VM, not its disks. The page had been dividing those "
         "totals by each other and calling the result disk usage.",
   fix="<code>layoutEx</code> — the VM's actual files, per kind — makes the split exact rather than "
       "modelled. The bar is the disk files against what the disks were allocated; swap has its own "
       "line; the maximum keeps it as a term. vSphere files a vSAN disk under "
       "<code>diskDescriptor</code> and a VMFS or NFS one under <code>diskExtent</code>, and the "
       "host's userworld swap under <code>uwswap</code>, which belongs with the swap file.",
   why="Measured also means measured as nothing: on NFS the swap file is sparse and vSphere reports it "
       "as zero, which is exactly how it counts it in the ceiling. The modelled figure — memory minus "
       "reservation — is now used only where the layout cannot be read at all, because falling back on "
       "a real zero invented twenty-one gigabytes on the lab.",
   tag="ux"),

 dict(n=162, area="Storage", title="194% of a disk",
   symptom="A VCF host with 872 GB of thin disks read <code>1.7 TB of 872.0 GB  194%</code>. Thin disks "
           "cannot hold more than they were given, so the figure was not a fact about that VM — it was "
           "a unit error being shown to the operator.",
   cause="Every storage figure vSphere reports is datastore space, replicas included, and the "
         "allocation is what the guest sees. Under FTT=1 a full VM therefore reports exactly twice its "
         "allocation. Measuring the disk files with <code>layoutEx</code> made the split between disk "
         "and swap exact but did not change the units.",
   fix="The bar divides the policy's replica factor back out, so both sides of it are the guest's view "
       "and a full VM reads 100%. The same VM now reads 97%, which is what a nearly-full set of thin "
       "disks should read. The datastore side is not lost: it is the first term of the maximum, shown "
       "as the multiplication it is, and the total is repeated in that colour beside the bar — "
       "<code>(max 1.8 TB)</code> — so the picture and its arithmetic read as one fact.",
   why="The percentage is clamped at a hundred as well as corrected. Snapshots and other objects can "
       "genuinely push datastore usage past disks × factor, and when they do they belong in the "
       "maximum, not in a bar whose question is how full the disks are. This is the third unit "
       "confusion in this one block — replicas in the numerator, swap in the numerator, and now "
       "replicas against a guest-side denominator — each of which looked reasonable until it was "
       "rendered against a real VM.",
   tag="bug"),

 dict(n=163, area="Storage", title="One colour per part, everywhere a part is named",
   symptom="The maximum read as a wall of one colour — <code>1.7 TB disks + 128.1 GB swap + 6.8 GB "
           "other objects = 1.8 TB</code> — so relating a term to the row it came from meant reading "
           "the words rather than seeing the link.",
   cause="The line was built as text with a single style, because the parts had no identity beyond "
         "their labels.",
   fix="Each term now says which part it is — <code>disks</code>, <code>swap</code>, <code>other</code> "
       "— and the theme says what a part looks like: cyan, violet, and a cool grey-blue for the "
       "remainder. The swap row, the allocation and every disk quantity in the tool take the same "
       "colours, so a figure on one line is recognisable as the same kind of thing on another.",
   why="The part comes from the model rather than from the surface drawing it, for the same reason a "
       "storage policy's tags do: two places deciding what a swap figure looks like is two places for "
       "it to drift. What did <em>not</em> change colour is swapped memory in the pressure line — that "
       "red means the host is taking memory back from a guest, which is a warning, not a category. "
       "The <code>(max …)</code> repeated beside the bar went at the same time: with the arithmetic "
       "spelled out underneath it was saying the same thing twice.",
   tag="ux"),

 dict(n=164, area="Storage", title="A 131 GB snapshot the tool could not see",
   symptom="Four VMs on the provider vCenter carry snapshots. The oldest is 341 days old and its redo "
           "log has grown to 131 GB — larger than the 52 GB base disk under it. Another holds 441 GB. "
           "Nothing in this tool showed any of them, and the disk figures counted the redo logs as disk "
           "usage, so the VM read as having written two and a half times its own allocation.",
   cause="<code>summary.storage</code> totals the VM. Splitting disks from swap with "
         "<code>layoutEx</code> was not enough: a redo log is a disk file, and it is the one file that "
         "grows for a reason that has nothing to do with the disk.",
   fix="<code>layoutEx.disk[].chain</code> is ordered — the first unit is the flat file the VM was "
       "created with and every unit above it exists because a snapshot is pinning the one below. The "
       "base is disk usage, the rest is snapshot consumption, and the two are separate figures, "
       "separate colours and separate terms in the maximum. The tree itself is on the storage page: "
       "when each was taken, how old, with memory or without, which one is current, and what each is "
       "holding.",
   why="The reading side of snapshots. Creating, removing and reverting are command-line verbs, each "
       "guarded by its cost — this pane only reads, because a snapshot operation on the wrong VM is "
       "unrecoverable and has no business two keystrokes from a cursor. "
       "Per-snapshot sizes are shown only for a linear chain: a branched tree has more redo logs than "
       "the mapping can account for, and a size attributed to the wrong branch is worse than none.",
   tag="ux"),

 dict(n=165, area="Safety", title="The CD-ROM nobody remembers connecting",
   symptom="A VM with a mounted ISO or a passed-through client device will not vMotion, and the tool "
           "showed neither — not in a list, not on the detail page, nowhere.",
   cause="CD devices were only ever written to, by <code>vm iso mount</code>. Nothing read them back.",
   fix="A loud <code>CDROM</code> chip at the top of the VM page whenever a device is <em>connected</em>, "
       "and a row per device in the storage section including the ones that are configured but "
       "disconnected — those are a stale mount rather than a blocked migration, so they are named "
       "without being shouted about.",
   why="A client device is the worse case and gets the same treatment: the drive belongs to whichever "
       "workstation had the console open, so the VM is pinned to a host by something that is not even "
       "in the datacentre. The chip sits beside the snapshot one and a third for a VM blocked on a "
       "question — three facts that are invisible in every list and each of which turns a routine "
       "operation into an incident.",
   tag="ux"),

 dict(n=166, area="Safety", title="Three checks that cost nothing and catch a failed change",
   symptom="A VM blocked on a question is powered on, frozen, and indistinguishable from a healthy one "
           "in every list. A datastore mounted on three hosts of four works until HA puts a VM on the "
           "fourth. A DRS fault explains a VM that will not move, and nothing showed any of them.",
   cause="All three are properties vCenter already returns, or one scalar away. None had been asked for.",
   fix="<code>runtime.question</code> joins the VM property set and becomes a red chip. The datastore "
       "page subtracts the hosts that mount it from the hosts in its clusters. The cluster's DRS block "
       "lists faults with the VM and the reason, and standing recommendations — which under fully "
       "automated DRS mean somebody has to press something.",
   why="The mount check needed a second look before it was worth having: on the provider it fired on "
       "four local disks, each mounted on exactly one host of four, which is what a local disk is. "
       "<code>summary.multipleHostAccess</code> is vSphere's own answer to <em>is this shared</em>, and "
       "gating on it turned four false alarms into silence. A check that cries wolf is one nobody reads "
       "— so the fixture now carries a genuinely partial mount, to prove the check still fires.",
   tag="ux"),

 dict(n=167, area="Alarms", title="A pane that could show an alarm and not touch it",
   symptom="The alarms pane listed every triggered alarm on the vCenter and offered nothing to do about "
           "one. Acknowledging a known problem so it stops shouting meant the H5 client.",
   cause="The alarm records carried names — enough to read, not enough to act. "
         "<code>AlarmManager</code> identifies an alarm by two managed objects, and neither was kept.",
   fix="Alarms carry those two references now, and <kbd>x</kbd> opens the same actions pane every "
       "object's operations are behind, with the only two things vCenter permits: acknowledge, and "
       "reset to green. Both exist on the CLI as <code>alarm ack</code> and <code>alarm reset</code>, "
       "with an <code>alarm list</code> that prints the key each takes.",
   why="Each says what it really does rather than what it sounds like. Acknowledging leaves the alarm "
       "red and records who accepted it — it is not a fix and should not look like one. A reset "
       "condition alarm goes red again the moment vCenter re-evaluates it, which is the alarm working, "
       "not the reset failing. Neither was exercised against a live vCenter: no lab environment has a "
       "triggered alarm, and the one that does is production and read-only by standing rule.",
   tag="ux"),

 dict(n=168, area="Troubleshooting", title="What happened to this object",
   symptom="The detail pages showed alarms and tasks and no events. <em>What happened to this VM in the "
           "last hour</em> meant leaving the TUI, and on the CLI it did not work at all.",
   cause="Two things. The pane had never been built — and <code>recent_events</code> asked for "
         "<code>RecursionOption.self_</code>, which does not exist. pyVmomi keeps vSphere's own "
         "spelling for that enum even though it shadows a Python keyword, so every per-object query "
         "raised an AttributeError. Every query without an entity worked, which is why it had gone "
         "unnoticed.",
   fix="An events pane on <kbd>v</kbd> from any detail page, newest first, errors in red, and a "
       "top-level <code>events</code> command that takes an object of any type. The enum is spelled "
       "vSphere's way, with a test that pins both the spelling and its absence in the other form — and "
       "the same test caught the identical bug one function above, where <code>vm tasks &lt;ref&gt;</code> "
       "had been raising the same AttributeError against <code>TaskFilterSpec</code>.",
   why="<kbd>v</kbd> rather than the obvious <kbd>e</kbd>: <kbd>e</kbd> is catalog edit, and the keymap "
       "test refused the collision — correctly. <kbd>v</kbd> sits beside <kbd>g</kbd>, and both are "
       "views of what surrounds an object rather than operations on it. The datastore page's own "
       "expansion moved to <kbd>Space</kbd> at the same time, which is what expands things everywhere "
       "else. Scoped to the object itself, not its children: a cluster's own events are about the "
       "cluster, and four hundred VM power-ons underneath would bury them.",
   tag="bug"),

 dict(n=169, area="Access", title="The address is on the screen; typing it again is the error",
   symptom="Reaching a host or a guest meant reading an address off the pane and retyping it into "
           "another terminal — which is exactly where transcription errors come from.",
   cause="Nothing connected the tool's knowledge of where an object lives to the shell the operator "
         "was going to open anyway.",
   fix="<kbd>h</kbd> on a detail page hands the terminal to <code>ssh</code> and takes it back when the "
       "session ends, and <code>host ssh</code> / <code>vm ssh</code> do the same from the CLI by "
       "replacing the process, so the session behaves exactly as if it had been typed — your keys, "
       "your agent, your exit code.",
   why="Textual's <code>suspend</code> rather than a bare subprocess: ssh inheriting a screen still in "
       "raw mode is a session you cannot type into. A host goes as root, since ESXi has no other "
       "interactive account worth guessing; a VM goes as whoever the operator's own ssh config says, "
       "because inventing a username on somebody else's guest is how you get a failed login and a "
       "locked account. Where there is nothing to connect to the pane says which of the three reasons "
       "applies rather than doing nothing.",
   tag="ux"),

 dict(n=170, area="Operations", title="Maintenance mode, before you ask for it",
   symptom="Entering maintenance mode was one action and a hope. vCenter reports that a VM cannot be "
           "migrated at the moment it fails to migrate it — with the host half evacuated, DRS retrying, "
           "and somebody watching a progress bar that has stopped.",
   cause="Everything needed to answer <em>will this work</em> was already collected and nothing put it "
         "together.",
   fix="An EVACUATION block on the host page and in <code>host info</code>: how many VMs are running, "
       "how much memory they need against what the rest of the cluster has free, and which VMs cannot "
       "move — with the reason. A host alone in its cluster says so rather than showing an encouraging "
       "green tick.",
   why="Three reasons account for almost all of it and all three are knowable in advance: a CD device "
       "pinning the VM to this host, a disk on storage no other host mounts, and a portgroup no other "
       "host has. This is deliberately not a compatibility check — vCenter does that properly and this "
       "cannot. It is the list of things you would rather know before you start.",
   tag="ux"),

 dict(n=171, area="Navigation", title="Where is this VM, across four vCenters",
   symptom="<kbd>Ctrl+K</kbd> searches the environment you are connected to. With four registered, the "
           "question an operator asks most — <em>which one is it in?</em> — meant connecting to each in "
           "turn and searching again.",
   cause="Searching live across every environment would be four handshakes and several seconds before "
         "the first letter had finished being typed.",
   fix="Each environment writes a small index — name, path, type, moref and the addresses a search "
       "matches on — and <code>@</code> in the palette widens the search to all of them, grouped by "
       "environment with the age of each index shown. <kbd>Enter</kbd> on a hit connects to that "
       "vCenter and opens the object, resolved live by moref rather than drawn from the index. "
       "<code>find --all-envs</code> does the same from the CLI, and <code>index</code> writes one.",
   why="Three promises keep it honest. The connected environment is never served from the index — it "
       "is live and on screen. Nothing is fetched behind your back: an environment with no index is "
       "reported as unindexed rather than quietly logged into. And the index holds nothing that is not "
       "already on the screen — no credentials, no properties nobody asked for — written 0600 beside "
       "the config. Staleness is shown rather than hidden: the age sits in the group header, and the "
       "threshold at which it counts as stale is a setting on F10, because how often an estate is "
       "renamed is not something this tool can know. Indexing all four here takes about a second and "
       "produces 252 objects.",
   tag="ux"),

 dict(n=172, area="vSAN", title="The three questions you ask before touching a vSAN cluster",
   symptom="The vSAN section listed configuration — architecture, auto-claim, checksum — and answered "
           "none of the questions an operator opens it with: is every node there, is it rebuilding, and "
           "how much of the raw capacity is gone.",
   cause="Health and resync were assumed to need the vSAN Management SDK, which this tool does not "
         "speak. Two of the three do not.",
   fix="<code>QueryHostStatus</code> per host gives health, the master/backup/agent role, and — the "
       "useful part — how many members <em>that host</em> can see. <code>QuerySyncingVsanObjects</code> "
       "gives the resync queue, and <code>QueryPhysicalVsanDisks</code> the raw capacity. Three calls, "
       "no SDK, and the page now says whether it is safe to take a host out.",
   why="Membership is checked even when it passes, because a partition is the condition that halves "
       "your availability while every VM keeps running — a silent check is one nobody knows is being "
       "made. The capacity figure is labelled raw, before replication, since a VM's own storage figures "
       "already account for its policy and adding the two together is how people talk themselves into "
       "believing a cluster has twice the room it has. Cache devices are excluded on OSA and included "
       "on ESA, which has no cache tier — and the disk-balance table stops calling an ESA storage pool "
       "a disk group. What is still out of reach is named on the page rather than left to be assumed: "
       "the health check catalogue, dedup savings ratios, per-object compliance.",
   tag="ux"),

 dict(n=173, area="Navigation", title="A shaped question is rarely about one vCenter",
   symptom="Advanced Search searched the environment you were connected to, and the indexes of the "
           "other three sat unused unless you thought to type <code>@</code>.",
   cause="The scope was inherited from Ctrl+K, where local-first is right: that pane is about getting "
         "somewhere fast.",
   fix="Advanced Search spans every environment by default, with an ENV column and the scope as the "
       "first row on Ctrl+F. Narrowing to one is a choice, and it is the choice that unlocks the "
       "per-type fields, because an index holds names and paths rather than a VM's memory.",
   why="It also found a real bug the moment it ran: the table keyed its rows by moref, which is unique "
       "within one vCenter and not across four — every environment has a <code>vm-1</code>. Keys carry "
       "the environment now. Opening a row from elsewhere connects and resolves it live rather than "
       "drawing the page from the index, which is a photograph.",
   tag="ux"),

 dict(n=174, area="vSAN", title="Where the space went, without the SDK that answers it",
   symptom="A datastore reports its usage as one number. Which of the 735 GB on this vSAN cluster is "
           "disk, which is swap and which is a snapshot nobody deleted was a question only the vSAN "
           "Management SDK could answer.",
   cause="The breakdown was assumed to be vSAN's to give. It is — in vSAN's own categories. The "
         "categories an operator can act on are a different list.",
   fix="Taken apart from the VMs instead: every file a VM owns is already classified for its own page, "
       "so summing that classification across the datastore gives virtual disks, snapshots, swap, "
       "logs, and what is left. One batched <code>collect_for</code> of every VM's layout — ten VMs in "
       "0.02 s — rather than a read each.",
   why="The remainder is labelled <em>unattributed</em> and explained rather than folded into another "
       "row: it is vSAN's own objects, templates, and anything the datastore does not list as a VM. "
       "Files are counted where they live, by the datastore name in their path, so a VM spanning two "
       "datastores is not charged to both. The four categories are the four the VM page already "
       "colours, so one palette serves the object and the datastore it sits on.",
   tag="ux"),

 dict(n=175, area="Scope", title="Parity, in one direction",
   symptom="Seven mutating VM commands and most of the vApp group had no TUI action, and three documents "
           "described that as an open debt to be closed.",
   cause="The founding rule was written as <em>every capability exists on both surfaces</em>, which reads "
         "as symmetric and is not. It was a good rule about the TUI and an accidental one about the CLI.",
   fix="Stated as it is meant: <strong>nothing in the TUI that you cannot script</strong>. Every TUI "
       "action still has to map to a command, and a test still fails the build if one appears without. "
       "The reverse is not required — the README, the artifact and the audit that recorded the debt all "
       "say so now.",
   why="The two surfaces are not the same tool. An operation that wants a form, a confirm and somewhere "
       "to report progress is a different thing from a flag on a command you already run in a loop, and "
       "building every CLI verb a wizard would add screens nobody opens. Kept one-way because that "
       "direction is what makes the tool trustworthy: anything you learn interactively can go into a "
       "runbook unchanged. What goes into the TUI from here is decided case by case, on request, rather "
       "than by a list that has to be worked through.",
   tag="decision"),

 dict(n=176, area="Sessions", title="RemoteDisconnected, over the inventory somebody was reading",
   symptom="A TUI left open long enough came back with "
           "<code>RemoteDisconnected: Remote end closed connection without response</code> — as a "
           "traceback, filling the screen, reported by an operator rather than by a test.",
   cause="Recovery only understood one death. A session expiring says <code>NotAuthenticated</code> and "
         "was handled; the socket underneath being recycled by vCenter, a load balancer or a firewall "
         "arrives as a transport error with no fault attached, and nothing caught it. Textual reports "
         "an exception inside a worker by replacing the screen with a traceback, which is right for a "
         "bug and wrong for plumbing.",
   fix="<code>is_transient</code> recognises both deaths, and every worker that talks to vCenter runs "
       "behind a guard that reconnects and runs the same work again — once. A failure that survives "
       "that becomes one line at the bottom of the screen, with the traceback in the log where it can "
       "be read afterwards. The task pane, which holds a collector open for as long as it is on screen, "
       "rebuilds the collector instead and keeps waiting.",
   why="Writing the classifier broke an existing test, which was right to break: Python links an "
       "exception raised inside an <code>except</code> block to the one being handled, so a wrong "
       "password raised while recovering from an expired session carries the expired session in its "
       "context. A chain walk that did not stop at the fault first would have retried a bad credential "
       "forever and locked the account. Any answer from vCenter — including a refusal — now means the "
       "connection is alive and the failure is real.",
   tag="incident"),

 dict(n=177, area="Alarms", title="A reset that called a method vSphere does not have",
   symptom="Choosing <em>reset to green</em> on an alarm reported <code>unexpected error</code>.",
   cause="<code>AlarmManager.SetAlarmStatus</code> does not exist. The pane was written against a method "
         "name that reads exactly like the H5 client's button, and the pane could not be exercised: no "
         "lab environment has a triggered alarm, and the one that does is production and read-only. "
         "That was written down at the time and it was not enough.",
   fix="What the API actually offers: <code>AcknowledgeAlarm</code> takes one alarm, and "
       "<code>ClearTriggeredAlarms</code> takes a <em>filter</em> — status, entity type, trigger type, "
       "with no entity field at all. So there is no per-alarm reset to build, and the action now says "
       "<em>clear N of this kind</em>, lists exactly which alarms that is, and confirms.",
   why="Only the event-triggered ones are cleared. A metric alarm is re-evaluated within seconds and "
       "comes straight back, so sweeping it up is a flicker that hides a condition which is still true. "
       "The lesson is the one the tool keeps relearning: a call that cannot be run against a real "
       "vCenter is not written, it is guessed — and this one was guessed from a method name that sounds "
       "right.",
   tag="api-drift"),

 dict(n=178, area="Layout", title="Actions cut at twenty, in two places, differently",
   symptom="The alarm pane's action menu read <code>stays red, records w</code> and "
           "<code>clear 1 of this kindconfirms</code> — a note missing its last characters and a label "
           "with no gap after it.",
   cause="Both renderings of the action list — the modal on <kbd>x</kbd> and the column the detail page "
         "draws beside the object — padded the label to twenty and cut the note at twenty, or sixteen, "
         "depending on which of the two you were looking at. A label exactly twenty characters long "
         "left no gap; a note longer than twenty lost its end.",
   fix="One helper for the note, shared by both, and widths measured from the actions actually in front "
       "of the reader. The modal is auto-width and cuts nothing. The detail page's column is fixed, so "
       "it measures the widget and cuts what is left over with an ellipsis — a note that ends mid-word "
       "with no marker reads as the whole note.",
   why="A short confirmation now shows itself instead of the word <em>confirms</em>: <em>evacuates or "
       "refuses depending on DRS</em> tells an operator what they are agreeing to, where <em>confirms</em> "
       "only says that something is dangerous. Long ones still collapse to the word, because half a "
       "warning is worse than one that means <em>read this first</em>.",
   tag="layout"),

 dict(n=179, area="Lifecycle", title="Ordering by build number offers a 9.0 vCenter a downgrade",
   symptom="The first cut of the update check picked the highest build in the feed that was higher than "
           "the running one. Against a 9.0 vCenter it confidently offered <em>vCenter Server 8.0 U3j</em>.",
   cause="VMware build numbers rise monotonically per <em>product</em>, not per version line, and the two "
         "lines are worked on at the same time. 8.0 U3j is build <code>25413364</code>; 9.0.2 is "
         "<code>25148086</code>. The 8.0 patch is genuinely newer in time and genuinely lower in version, "
         "so a build comparison ranks it first and calls a downgrade an update.",
   fix="Candidates are filtered to the same <code>minorRelease</code> as the running version before "
       "anything is compared, and the line is derived from the version rather than the build. Both feeds "
       "already carry the field; nothing had to be inferred.",
   why="This is the feature's entire value, not a detail of it: the request was <em>don't suggest 9 if "
       "the vCenter is 8, and don't suggest 9.1 if 9.0 is used</em>. It also solved a problem I had not "
       "thought about — the ARM builds carry lines of their own (<code>7.0ARM</code>, <code>8.0ARM</code>), "
       "so an x86 host stopped being offered an ARM fling without the code needing to know ARM exists. "
       "A test asserts the 9.0 case specifically, including that 8.0's newest build outranks 9.0's, so "
       "the trap cannot be re-entered by someone simplifying the comparison.",
   tag="correctness"),

 dict(n=180, area="Lifecycle", title="Two feeds, one key, two different shapes underneath it",
   symptom="The ESXi update check worked and the vCenter one silently found nothing — no error, no empty "
           "feed warning, just an arrow that never appeared.",
   cause="Both V2 feeds are <code>{\"data\": {\"&lt;product&gt;Releases\": …}}</code>, which reads as one "
         "format. What sits under that key is not: ESXi is a flat build → release map, vCenter is split "
         "by installer OS (<code>linux</code>, <code>windows</code>) and <em>then</em> by build. One "
         "parser walked the vCenter branch names as if they were builds and produced nothing.",
   fix="The shapes are unwrapped explicitly, per product, rather than guessed at. Windows vCenter ended "
       "at 6.7 and everything from 7.0 on is the appliance, so <code>linux</code> is the branch that "
       "matters — but both are read when the running OS is unknown, since a 6.5 estate on Windows is a "
       "real thing and build numbers are unique across both.",
   why="A parser that guesses between two shapes fails silently on the one it guessed wrong, which is "
       "exactly what happened. The tests parse trimmed copies of the <em>real</em> feeds rather than "
       "hand-written records, because the shape is the part that breaks and a fixture invented here "
       "would have agreed with whatever the parser expected.",
   tag="latent"),

 dict(n=181, area="Lifecycle", title="A cache keyed by product answered for the previous config directory",
   symptom="The host detail page showed an update row in one test and none in the next, with the same "
           "host and the same feed.",
   cause="The host list asks for the feed once per row per repaint, so it is memoised. Keying that memo "
         "by product alone means the first read wins for the life of the process — and the unit suite "
         "gives every test its own temporary config directory, so one test's feed answered for the next "
         "test's empty one.",
   fix="The memo is keyed by the file's mtime and size, so a rewritten feed is picked up and an unchanged "
       "one is still not reparsed.",
   why="The test suite found it, but the bug is not a test artefact: the same memo would have ignored a "
       "<code>zcli-vsphere env version --refresh</code> run in another terminal for as long as the TUI "
       "stayed "
       "open, which is the normal way to use the two together. Size as well as mtime, because a "
       "filesystem with one-second timestamp granularity would otherwise serve a stale feed for a second.",
   tag="caught-by-test"),

 dict(n=182, area="Docs", title="Two screens could not be photographed without a vCenter",
   symptom="The website needed a picture of the connection probe and of the sync confirmation. Neither "
           "could be rendered: both were built inside a thread worker, from data that only exists once a "
           "real transfer or a real login is under way.",
   cause="The formatting lived in the worker beside the work. Nothing could produce those pixels without "
         "a vCenter on the other end, which also meant nothing could test them.",
   fix="<code>probe_step</code> and <code>confirm_spec</code> lifted to module level, taking their inputs "
       "and returning what is drawn. The screens call them; a snapshot test calls them with a written-down "
       "probe transcript and a plan built in the test.",
   why="Exactly the reasoning that put <code>progress_line</code> at module level after the first sync "
       "died on a field I had invented — the formatting was buried in a closure inside a thread and "
       "nothing caught it. Wanting a screenshot is a weaker motive than wanting a test, but it points at "
       "the same code for the same reason: anything that cannot be rendered without a vCenter cannot be "
       "checked without one either.",
   tag="design"),

 dict(n=183, area="Docs", title="A page about vSphere scrolled sideways on a phone",
   symptom="The website overflowed horizontally at 390&nbsp;px — every heading and paragraph 300&nbsp;px "
           "wider than the viewport, with a scrollbar under the whole page.",
   cause="Every wide block — the command tables, the terminal captures, the SVG frames — already had its "
         "own <code>overflow-x: auto</code>. But a grid item's automatic minimum size is its content, so "
         "the column itself grew to fit the widest thing inside it and the scrollers never had anything "
         "to scroll. The rule was right; the track it lived in was not allowed to be narrower than its "
         "contents.",
   fix="<code>min-width: 0</code> on the grid children. This book had the same fault for the same reason "
       "— its tests table and its wider captures — plus long inline <code>&lt;code&gt;</code> spans, "
       "which are single unbreakable tokens by nature and needed <code>overflow-wrap: anywhere</code> "
       "before they would fold.",
   why="It had been in both pages since they were written and nothing caught it, because they are only "
       "ever built and eyeballed on a desktop. Found by driving the built files in a headless browser at "
       "three widths — which also checked the new search box for console errors, ranking and keyboard "
       "behaviour, and is a far better test of a page than reading its source.",
   tag="layout"),

 dict(n=184, area="Docs", title="The website's left rail had a bottom half you could not reach",
   symptom="Reported by the operator: the menu does not scroll, so getting to a link near the "
           "end of it means scrolling the article past everything you were reading.",
   cause="<code>position: sticky</code> pins a box; it does not make a box taller than the "
         "viewport usable. The rail listed every part <em>and</em> every subsection — sixty-eight "
         "links, roughly 2,600&nbsp;px — inside a 900&nbsp;px window with no scroller of its own, "
         "so its last third existed only in the document, never on screen. It was also "
         "<code>display: none</code> below 1080&nbsp;px, which is to say a phone had no navigation "
         "at all and nobody had noticed because the page is built on a desktop.",
   fix="Three replacements built side by side and driven in a headless browser rather than "
       "argued about: a rail that scrolls itself and follows the article, a rail folded to "
       "just the part you are in, and a horizontal top bar whose second row is the current "
       "part's subsections. The top bar was chosen. Two rows, both scrolling sideways rather "
       "than wrapping, and on a phone the subsection row is dropped and the parts get a line "
       "of their own — so a phone finally has a way around the page.",
   why="The losing two were deleted rather than kept behind a flag. A layout nobody renders is "
       "a stylesheet that rots, and this repository already made that call once when the flat "
       "list views were removed for being a second way to do one thing. What is worth keeping "
       "is the comparison, which is this entry. Two real bugs fell out of building them: "
       "<code>margin:0 auto</code> on a grid item makes it shrink-to-fit its max-content "
       "instead of filling the track, so on a phone <code>main</code> sized itself to the "
       "66-character measure inside a 334&nbsp;px column; and <code>scrollIntoView</code> walks "
       "every scrollable ancestor including the document, so keeping the active tab visible "
       "dragged the whole page 32&nbsp;px sideways.",
   tag="reported"),

 dict(n=185, area="Logging", title="<code>--log-file</code> moved the log it claimed to add to",
   symptom="Asked where the log an operator should send in actually lives — and three "
           "separate answers turned out to be wrong.",
   cause="<code>target = log_file or (log_dir() / \"zcli-vsphere.log\")</code>. The flag's own "
         "help text read <em>Extra log sink</em> while the code made it an <em>only</em> log "
         "sink, so an operator told <em>run that again with <code>--log-file /tmp/x.log</code></em> "
         "would silently stop writing to the place they had just been told to look. Separately, "
         "the README documented <code>~/.local/state/…</code> and nothing else — right on Linux, "
         "wrong on macOS and Windows, including on the machine this is developed on — and "
         "<code>config path</code> printed the config, key and cache but not the log, which is "
         "the one path a bug report needs.",
   fix="<code>--log-file</code> adds a sink and the always-on one keeps writing; no rotation on "
       "the explicit path, because naming a file means that file rather than that file and four "
       "numbered friends. <code>log_path()</code> is now computed in one place, so the sink and "
       "anything that reports the location cannot disagree. <code>config path</code> prints it, "
       "and the index directory it was also missing. The README lists all three platforms and "
       "leads with the command, since that answer is right everywhere.",
   why="A log nobody can find is a log that does not exist, and a flag that does the opposite "
       "of its help text is worse than one that does nothing. The path also moved into a "
       "<code>ZCLI_VSPHERE_STATE_DIR</code> override, matching the config and cache ones — "
       "without it, any test that configured logging appended to the operator's own rotating "
       "log, which is how these tests would have been written wrong.",
   tag="reported"),

 dict(n=186, area="Logging", title="The log pane was a box nothing ever filled",
   symptom="Asked whether the TUI could set a log level. It could not — and the pane the "
           "question was about turned out to display nothing at all.",
   cause="<code>Ctrl+L</code> toggled an eight-row <code>#logpane</code> Static. The buffer "
         "behind it, <code>log.TAIL</code>, had been written to since the first commit and "
         "read by <em>nothing</em>: no code anywhere called <code>update()</code> on that "
         "widget. Toggling it swapped a blank box in and out. No test touched it, which is "
         "how it survived. The buffer had a second fault of its own — it was appended from "
         "<code>_scrub</code>, which loguru runs once <em>per sink</em>, so every line at "
         "WARNING or above passed both the console and the file filter and was recorded "
         "twice while DEBUG lines were recorded once.",
   fix="A real viewer on <kbd>F12</kbd>, beside <kbd>F10</kbd> for settings — the app-level "
       "panes are function keys. Time, level, module and message, with loguru's own colour "
       "scheme in this app's palette and bold as well as coloured for the levels that "
       "matter. <kbd>+</kbd>/<kbd>-</kbd> move the threshold as they adjust a value in "
       "Settings, <kbd>r</kbd> refreshes and <kbd>y</kbd> copies the file path, as they do "
       "everywhere else. Tailing moved onto the file sink's filter, which is unconditional "
       "and always at DEBUG, so every record is buffered exactly once. The level is also an "
       "F10 setting, which needed a third kind of control there — a choice — and every "
       "control was widened to one column so adding it did not shift every label below it.",
   why="Two ways to look at the logs would have been an accumulation, and one of them did "
       "not work, so <kbd>Ctrl+L</kbd> and its stylesheet went. The threshold is deliberately "
       "a <em>display</em> setting: the file sink stays at DEBUG whatever it says, so turning "
       "it down can never cost you the line you would have wanted afterwards. Its first "
       "stylesheet re-declared the header, padding and footer the shared modal skeleton "
       "already provides, and put a <code>border-top</code> on a one-cell footer — which "
       "squeezed the footer text out of existence. That is precisely the failure the "
       "skeleton exists to prevent, in the first pane written after it.",
   tag="latent"),

 dict(n=187, area="Logging", title="A log with nothing in it to read",
   symptom="Asked for logs good enough that a report could be a description plus a "
           "<code>DEBUG</code> file. Forty-six log calls in the whole codebase, and none in "
           "<code>inventory</code>, <code>config</code>, or the CLI entry point.",
   cause="Logging had been added where something had once gone wrong — twelve calls in the "
         "importer, eight in the session — and nowhere else. The modules a report actually "
         "implicates were silent: the collector every screen reads through, the precedence "
         "that decides which vCenter is used, and the command line itself.",
   fix="Four additions, each at a choke point rather than spread over call sites. The "
       "collector logs type, object count and elapsed time, and says so when a type comes "
       "back empty. <code>resolve_env</code> names which of <code>--env</code>, the "
       "environment variable and the saved default won. The CLI logs its invocation and "
       "version on the way in and its exit code and reason on the way out. And every one of "
       "the forty mutating operations logs through <code>ops.task</code>, the single "
       "function they all wait in.",
   why="Sprinkling forty log lines by hand is how logging drifts: the next operation added "
       "gets none. One line in the funnel covers powering on a VM, growing a disk and "
       "entering maintenance mode alike and cannot be forgotten. The empty-inventory line "
       "earns its place for the same reason the update check distinguishes <em>no data</em> "
       "from <em>up to date</em> — <em>the list is empty</em> and <em>the list took nine "
       "seconds</em> are identical in a log that says nothing either way.",
   tag="reported"),

 dict(n=188, area="Logging", title="Two INFO lines saying the same thing, one of them mine",
   symptom="Reported, from a real session, an hour after the logging pass landed: "
           "<code>task VirtualMachine.createScreenshot on zBox-136</code> immediately followed "
           "by <code>task VirtualMachine.createScreenshot on zBox-136 ok in 0.5s</code>. "
           "<em>Why do we have 2 identical lines, should we just keep the one with the "
           "timings?</em>",
   cause="Both were at INFO, and the second is the first plus the outcome and the duration — "
         "so the default view of the log carried every task twice, and the opening line said "
         "nothing the closing line did not. The opening line does earn its place in exactly "
         "one situation: a task that never finishes, where it is the only record of what was "
         "running. That situation is not INFO's job.",
   fix="The opening line drops to DEBUG; the completion line keeps INFO and the timing. "
       "Nothing is lost, because the file sink records DEBUG unconditionally — so the hang "
       "case is still in the file, and is still found by dropping the level, which is the "
       "first thing anyone does when a log at INFO does not explain something.",
   why="The same report exposed a second pair I had introduced in the same pass and not "
       "noticed: <code>inventory.rows_for</code> logged type, property count and row count "
       "immediately after <code>Session.collect</code> had logged type, property count and "
       "row count. That one is now reworded to say only what the collector cannot — the tag, "
       "since <code>vm</code> and <code>tpl</code> share one call and are split afterwards, "
       "and the elapsed time including enrichment, which is the number that answers <em>why "
       "was that screen slow</em>. Adding logging and reading logging are different jobs, and "
       "the second one found both of these within the hour.",
   tag="reported"),

 dict(n=189, area="Explorer", title="The tree started at the datacenter, so the vCenter had nowhere to be",
   symptom="Asked for the update information on the vCenter's and the ESXi host's detail "
           "pages rather than in a view of its own. The host had a page. The vCenter did not "
           "— and could not, because nothing in the app represented it.",
   cause="The explorer's roots were the datacenters. A datacenter is not the top of "
         "anything, it is a thing <em>inside</em> a vCenter, and a tree that starts there "
         "quietly asserts otherwise — which is why there was no row to select, no page to "
         "open, and nowhere for the vCenter's own version and updates to live.",
   fix="A <code>vc</code> object type, and one root node above the datacenters in every "
       "lens. Its row is <em>built</em> rather than collected: vSphere has no managed "
       "object for &ldquo;the vCenter&rdquo;, so the row comes from the session's "
       "<code>about</code> and the environment it connected with, which costs no round trip "
       "and works against the fixture session as well as a live one. Its page carries "
       "product, version and build, the update block, the connection, and inventory counts "
       "read from caches the tree has already filled. The Updates pane is gone; the same "
       "block renders on both pages through one function, so the same question is answered "
       "in the same shape whichever kind of thing you are looking at.",
   why="Three contract tests caught what the change broke, which is the entire argument for "
       "having them. <em>Two types share a glyph</em> — the new type had borrowed the "
       "host's icon. <em>Nothing to open from vc</em> — a page you can reach and cannot "
       "leave is where navigation stops, and the datacenters had to be spelled out as its "
       "children because their <code>parent</code> is a vSphere root folder rather than "
       "this. And a call to a <code>reload()</code> that does not exist. The glyph is the "
       "interesting one: the font the published pages embed is subsetted to the 155 glyphs "
       "the screenshots actually use, so a thirteenth type's icon would have rendered as a "
       "box for every reader of the website. It has no icon and falls back to the coloured "
       "three-letter tag every type already has for exactly this — which is right anyway, "
       "since it appears once, at the root, beside its own hostname.<br><br>"
       "The root is a row like any other, so several registered environments as several "
       "roots of one tree is a loop over a list rather than a redesign — but it is not built "
       "yet, and it needs more than a tree: several live sessions, their caches, and their "
       "connection lifecycles.",
   tag="reported"),

 dict(n=190, area="Explorer", title="Several vCenters in one tree, and what that costs",
   symptom="Asked for, once the root node existed: <code>c</code> in the environment "
           "manager connects an environment without switching to it, a column says which "
           "are in, and the explorer grows a root per connected vCenter.",
   cause="Not a bug — a feature the root node made cheap. Worth recording for what it "
         "forced into the open: the app had exactly one session, and every screen read it "
         "as <code>self.app.session</code> in forty-one places.",
   fix="<code>app.sessions</code> holds every live session in connection order and "
       "<code>app.session</code> is the active one among them. <code>c</code> toggles an "
       "environment in or out; the active one cannot be dropped, since it is what the "
       "header names and what everything without a row of its own reads. Every tree row is "
       "stamped with the session it came from, and the parenthood index is built per "
       "vCenter — morefs are unique within one and not across several, so a shared index "
       "would silently graft one estate's objects under another's.",
   why="Opening an object from another vCenter makes that vCenter active, rather than the "
       "page reading a session other than the app's. That is the deliberate limit of this "
       "change: rewriting forty-one call sites to read a per-row session would have been a "
       "much larger and much riskier edit, and half a page reading one vCenter while the "
       "other half reads another is a worse answer than switching. It is not a surprise, "
       "because the header says which environment you are in on every screen. The tree also "
       "opens differently once there is more than one: with a single vCenter it expands to "
       "the clusters as it always has, and with several only the roots open — three estates "
       "expanded at once is a thousand-line tree in which the second vCenter is off the "
       "bottom of the screen, which is the one thing a multi-vCenter tree exists to show.",
   tag="reported"),

 dict(n=191, area="Explorer", title="The second vCenter's tree was empty below the cluster",
   symptom="Reported within minutes of the multi-environment tree shipping: connect another "
           "environment and there is nothing under its clusters.",
   cause="<code>add_branch</code> decided whether a node had children by looking in "
         "<code>self._tree_index</code> — the <em>first</em> environment's parenthood map — "
         "while drawing the children from the right one. Morefs are unique within a vCenter "
         "and not across several, so a second-vCenter cluster was looked up in the first "
         "vCenter's index, found nothing, was drawn as a leaf, and everything under it "
         "ceased to exist. The two per-lens maps behind it had the same shape of fault, "
         "living on the screen where the next environment's index overwrote them.",
   fix="A <code>LensIndex</code> per environment, carrying its own children map and its own "
       "vApp and cluster maps, and passed down every branch. Nothing about parenthood can "
       "now be reached without saying which vCenter it is for.",
   why="The interesting part is why no test caught it, and why the first three tests written "
       "for it still did not. Both fixture sessions served the same rows out of a "
       "module-level table, so the first vCenter's rows were restamped as belonging to the "
       "second — and, worse for testing, both estates numbered their objects identically, so "
       "every lookup in the wrong index happened to succeed. Two fixture vCenters that "
       "cannot be told apart cannot test being two. A session for any environment other than "
       "<code>cloud</code> now gets its own row objects, its own morefs and its own "
       "datacenter name, and the regression test walks all four lenses. Reverting the fix "
       "with that in place fails three of them; before it, none. Two neighbouring tests also "
       "turned out to be asserting on the <em>source text</em> of the functions involved — "
       "one broke on a renamed local — and were rewritten to build the tree and look at it, "
       "which is what they were always meant to be checking.",
   tag="reported"),

 dict(n=192, area="Explorer", title="Making room for a second vCenter collapsed the first one",
   symptom="Reported straight after the multi-environment tree: it &ldquo;tends to collapse "
           "the tree view&rdquo;. Only resource pools and vApps should start closed.",
   cause="Two rules where there should have been one. Datacenters were collapsed whenever "
         "more than one environment was connected — my own attempt to stop three estates "
         "filling the screen — and vApps were collapsed only in Hosts&nbsp;&amp;&nbsp;Clusters. "
         "So what started open depended on the lens <em>and</em> on how many vCenters "
         "happened to be connected, which is not something a reader can hold.",
   fix="One list, <code>CLOSED = (\"rp\", \"va\")</code>, applied everywhere and however "
       "many environments are connected. Everything else is the shape of the estate and "
       "starts open.",
   why="A pool and a vApp are units you open when you mean to — the cluster above them "
       "already lists every VM they hold, so opening them by default buries the hosts the "
       "view is for. Everything else is structure, and a tree that hides the machines behind "
       "two more keystrokes is a tree you have to work to read. Trading that away to make "
       "room for a second vCenter was a bad trade: it degraded the case almost everyone is "
       "in — one environment — to improve the one they are sometimes in. The test that "
       "guarded the old behaviour turned out to be the third in this file asserting on "
       "<em>source text</em>: it checked that two particular strings appeared inside "
       "<code>add_branch</code>. It is gone, replaced by one that opens the tree with one "
       "environment and with two and looks at which nodes are actually closed.",
   tag="reported"),

 dict(n=193, area="Settings", title="What starts expanded is a preference, and F10 needed sections to hold it",
   symptom="Asked for, after the expansion rule was settled: make it an option, and split "
           "F10 into sections — &ldquo;it&rsquo;s starting to have a lot of potential options "
           "for power users&rdquo;.",
   cause="Not a bug. Two of the three settings arguments in a row had been about which "
         "nodes start open, which is the signal that it is a preference rather than a rule "
         "to get right.",
   fix="<code>tree_expanded</code> on the settings, and one toggle per expandable type — "
       "built from the hierarchy table rather than listed by hand, so an edge added there "
       "cannot leave the pane behind. The pane grew section headings (APPEARANCE, EXPLORER, "
       "DATA) and a scrolling body, which needed a fourth kind of control: membership of a "
       "list, beside the checkbox, the number and the choice.",
   why="Headings, not tabs or sub-screens. The list is long enough to want grouping and "
       "nowhere near long enough to want navigating, and a heading costs no key and no new "
       "idea — <kbd>↑↓</kbd> still walks the settings and skips the headings, so there is "
       "one way to move around in there. Two things went wrong in the doing, both worth "
       "keeping: a scrolling body is <em>focusable</em> by default and took "
       "<kbd>↑</kbd>/<kbd>↓</kbd> for its own scrolling, so the cursor sat on the first "
       "setting while the pane scrolled underneath it — the keys did something, just not "
       "what the footer promised. And the scroll position was first computed from an "
       "estimate of how tall each row would be, which was wrong on the very first row and "
       "opened the pane already scrolled; it now records where each row actually landed as "
       "the text is built, because there is no need to guess about a thing being written "
       "right there.",
   tag="reported"),

 dict(n=194, area="Settings", title="Applying a setting changed nothing on screen",
   symptom="Reported: <em>Enter should also validate, and refresh the current view with the "
           "correct settings; esc/q/left doesn't refresh with the proper settings either.</em>",
   cause="Icons, bar widths and which nodes start open are all decided while a screen is "
         "<em>built</em>, and nothing rebuilt it. The setting was saved to the encrypted "
         "store and applied to the app, and the view behind the pane went on drawing what "
         "it had drawn before — so the footer said <em>saved as you go</em> while nothing "
         "moved, which is indistinguishable from the setting not working. <kbd>Enter</kbd> "
         "did nothing at all, and <kbd>←</kbd> was not bound.",
   fix="One convention, <code>apply_settings()</code>, on every screen that draws something "
       "a setting decides, each pointing at its own rebuild — and a test that fails if a "
       "view appears without one, which immediately caught the task pane. Changing a "
       "setting now rebuilds the view <em>as it changes</em> rather than on close, so the "
       "effect is visible behind the pane while you are still choosing. <kbd>←</kbd> joins "
       "<kbd>Esc</kbd> and <kbd>q</kbd> as back, the same as on a detail page.",
   why="<kbd>Enter</kbd> took two goes. My first answer was that it should apply the "
       "setting under the cursor and <em>not</em> close, because the keymap test refuses a "
       "key that means <em>act on the selection</em> in every other screen and "
       "<em>close</em> in one pane. The operator said no: Enter applies the configuration "
       "and closes the pane. They were right, and the rule was never in the way — every "
       "other modal here already does exactly that. The environment form, the template "
       "form and the property sheet all submit and close on Enter, and the test maps "
       "<code>submit</code> to the same idea as <code>open</code>. The settings pane is a "
       "form; it just had not been treated as one. <kbd>space</kbd> ticks a row, "
       "<kbd>Enter</kbd> is done with the whole thing.<br><br>"
       "One ordering trap on the way: <code>dismiss()</code> has to come <em>before</em> "
       "the rebuild. Rebuilding the explorer re-focuses its tree, and a screen that is no "
       "longer focused cannot dismiss itself — so the other order applied every setting "
       "perfectly and then left the pane sitting open on top of them.",
   tag="reported"),

 dict(n=195, area="Layout", title="Everything that cut a string, and why most of it should not have",
   symptom="Reported: events on the vCenter are truncated — followed by <em>check anything "
           "in this app that truncates strings; I don't think it's right to truncate "
           "anything until specified otherwise, textual tui/components should manage "
           "this.</em>",
   cause="A hundred and four cuts, added one at a time, each a number chosen for the "
         "terminal in front of me at the time. The events pane cut messages at ninety "
         "characters, which lost exactly the events worth reading: a vCenter login records "
         "the account, the source address and the API it arrived on, and everything past "
         "the account was gone.",
   fix="Four categories, three of them wrong. <strong>Error text</strong> — "
       "<code>str(exc)[:120]</code> and eight more — no longer cut at all: the end of a "
       "fault message is routinely the part naming the object. <strong>DataTable cells</strong> "
       "— nine of them — no longer cut either: Textual clips a cell to its column width "
       "already, and every hand-written cut was <em>tighter</em> than the column, so it "
       "cost characters there was room for. <strong>Reading panes</strong> wrap instead: "
       "the events pane has a width of its own now and wraps to it, with continuations "
       "aligned under the message rather than under the timestamp. What remains is "
       "<strong>hand-drawn columns</strong> — one Static drawing several columns itself, "
       "where a long value in the first pushes everything after it out of line. There is "
       "no component to manage that, so those go through one <code>theme.elide</code> that "
       "marks the cut with an ellipsis rather than pretending the value ended there.",
   why="The operator is right that a component should manage this, and the useful part of "
       "checking was finding how often no component was being asked to. A cut inside a "
       "DataTable cell is a second opinion about a decision the table was already making "
       "correctly. A cut on an error message is a decision about how much of a failure is "
       "worth reading, made by whoever wrote the line. Only the hand-drawn blocks are a "
       "real constraint, and naming the helper after what it does — elide, with a visible "
       "marker — keeps it obvious that they are the exception. Two unrelated defects "
       "surfaced in the same sweep: <kbd>v</kbd> on the vCenter refused outright because "
       "its row carries no managed object, when an unscoped event filter is precisely what "
       "the root should show; and three methods had been pasted into the events pane as "
       "well as the detail page by a scripted edit that matched the first anchor in a "
       "3,300-line file.",
   tag="reported"),

 dict(n=196, area="Testing", title="Fifty-five tests read the source instead of running it",
   symptom="Asked whether the suite is still relevant to the application. Four tests had "
           "already been caught this session asserting on the <em>text</em> of a function "
           "rather than on what it does — one broke on a renamed local, having never "
           "checked the property it was named for — which was reason enough to count them.",
   cause="Fifty-five of five hundred and seventeen assert that a literal appears inside one "
         "named function. They exist because the behaviour was hard to reach: the shared "
         "fixture deliberately carries no managed objects, so anything reading one could "
         "not be called at all, and grepping the function was the available substitute.",
   fix="Nothing wholesale. Three were rewritten to run the code — including one written "
       "earlier the same day, which is the point: the habit is easy to fall into and hard "
       "to see. A stub session built in the test reaches functions the shared fixture "
       "cannot, without giving that fixture managed objects it deliberately does not have. "
       "One assertion that could never fail — <code>f(x) == f(x)</code>, claiming a colour "
       "is stable between releases — now pins the value.",
   why="The measurement is the useful part, and the first attempt at it was wrong. "
       "Reversing the sort inside <code>cluster_metrics</code> left its source-scanning "
       "test passing, which looked like proof the test was worthless — until the function "
       "turned out to sort <em>twice</em>, so the behaviour had not changed and the test "
       "was right to pass. Reversing the second sort, the one that decides, is what shows "
       "it: the old assertions both still hold and the rewritten test fails. A claim about "
       "a test being weak is itself a claim that needs testing. The remaining fifty-two "
       "are listed rather than quietly rewritten, because each needs the behaviour made "
       "reachable and that is a change to the code, not to the test.",
   tag="reported"),

 dict(n=197, area="Release", title="Everything that was missing was scaffolding, not features",
   symptom="Asked what is missing before a release. The engineering was in better shape than "
           "the packaging: the README's first line still said <em>the code is not written "
           "yet</em>, there was no <code>LICENSE</code> file behind the MIT claim in the "
           "metadata, no CI, and nothing that verified the built wheel installs and runs.",
   cause="Five hundred tests that only ever ran on one laptop, on one Python, on one "
         "operating system — and a packaging test that checked the console script was "
         "<em>importable</em>, which is not the same as installed and runnable.",
   fix="A licence, a changelog, and CI across 3.11, 3.12 and 3.13 on Linux and macOS — all "
       "three verified locally first, so the matrix is a claim that was checked before it "
       "was made. A wheel job builds the artefact, installs it into an empty environment "
       "and runs the console script <em>from outside the checkout</em>, which is the only "
       "way to catch a package missing from the build config or an entry point that moved. "
       "It is also a test, marked slow, so it can be run without pushing. And "
       "<code>zcli-vsphere doctor</code>: versions, dependency versions, every path and "
       "what is configured, in one block that never reads a password and needs no network.",
   why="Windows is now stated as untested rather than implied as supported. The classifiers "
       "listed three Python versions and nothing ran on two of them; the same silence about "
       "the operating system was a bigger claim, since the parts most likely to differ — the "
       "ssh hand-off that suspends the TUI, the console flows — are exactly the ones nobody "
       "has exercised. Saying so costs nothing and is the difference between an untested "
       "platform and a broken promise. (<code>--non-interactive</code> once arrived for a "
       "related reason and was later removed for the opposite one: a second flag that also "
       "skipped a confirmation is a second way to authorise a destroy, and <code>-y</code> "
       "plus reads that never prompt already cover the cron-job case without it.)",
   tag="reported"),

 dict(n=198, area="Forms", title="The property sheet described a value instead of offering it",
   symptom="Reported: the OVF property pane is not great — the field belongs beside its "
           "label rather than on the next line, and the <code>type</code> column does not "
           "earn its place, since a property is obviously a string or a boolean or a list "
           "and those should be drawn as such.",
   cause="Both true. Every row spent two lines — a label of eight characters, then the "
         "field under it — which halved how many properties fitted in a pane. And the "
         "column that said <code>string</code> nine times out of ten was the form asking "
         "the operator to read a type and translate it: typing <code>true</code> into a "
         "text box for a boolean, and guessing the spelling of an enumerated value.",
   fix="Label left, field right, on one line — the same <code>.field</code> row the "
       "environment form has always used, so a property sheet and a connection form read "
       "as the same kind of thing. The widget is chosen from the descriptor: a boolean is "
       "a toggle, an enumeration is the picker the rest of the app uses, everything else "
       "is a text field. The <code>type</code> column is gone, because the widget now says "
       "what it was saying. The same shape for <em>Add a template</em>.",
   why="Enumerations needed the parser to grow first: the descriptor carries them in "
       "<code>ovf:qualifiers</code> as <code>ValueMap{&quot;thin&quot;,&quot;thick&quot;}</code>, "
       "which was being read and thrown away — so a property that had a list of legal "
       "values was being offered as a free-text box the operator could get wrong. Two "
       "faults fell out of building it. <code>Choice</code> padded a sixteen-cell label "
       "column even when the form supplied its own label, which pushed enumerated values "
       "out of line with every text field beside them. And the form focused its first "
       "field as <code>query_one(\"#prop-0\", Input)</code> — which raises "
       "<code>WrongType</code> on any OVA whose first configurable property happens to be "
       "a boolean, a crash that did not exist until the moment booleans stopped being "
       "text fields.",
   tag="reported"),

 dict(n=199, area="Typography", title="A thirteenth icon would have been a box for every reader",
   symptom="Asked what glyph the vCenter should have. It had none — it fell back to the "
           "coloured <code>vc</code> tag — and the reason was not taste.",
   cause="The published pages embed their own font, because Textual writes "
         "<code>font-family: Fira Code</code> into every SVG export and Fira Code has no "
         "icons, so the type glyphs would be boxes for anyone without a patched font — "
         "which is most people. The full Nerd Font is 2.2 MB, roughly 3 MB once base64'd "
         "into each page; subsetted to the glyphs actually used it is 9 KB. That subset "
         "was cut by hand, so it contained exactly the twelve icons that existed when it "
         "was cut. A thirteenth would have rendered correctly in the terminal of whoever "
         "added it and as a box for every reader of the website.",
   fix="A globe — the one thing that contains all the others, and distinct from the three "
       "it must not be confused with, since server is a host, building is a datacenter and "
       "sitemap is a cluster. The glyph list is no longer a list: "
       "<code>tools/subset_font.py</code> derives it from the object registry and from "
       "<code>theme</code>, unions it with whatever the current subset already carries, and "
       "rebuilds the file. A test fails the build if any type's icon is missing from it.",
   why="The test is the part that matters; the tool is executable instructions for when it "
       "fails, so the next person does not have to work out how to subset a font. Running "
       "the check immediately found more than the globe: fifteen ASCII punctuation marks no "
       "screenshot had yet used, and <code>⚠</code>. Those degrade gracefully — a browser "
       "falls back to another font for standard Unicode — while a private-use codepoint "
       "like the icons has no fallback anywhere and is always a box, which is the "
       "distinction worth knowing. It also turned up that <code>◐</code>, the "
       "maintenance-mode marker, is not in MapleMono at all and has always relied on that "
       "fallback. And the first build was 23 KB rather than 9: the subsetter keeps hinting "
       "and layout tables by default, which an SVG that draws one glyph at a fixed size "
       "cannot use.",
   tag="reported"),

 dict(n=201, area="Layout", title="The bar touched the number at the top of the range",
   symptom="Reported from the vApp view: <code>████████100%</code>, with the visualisation "
           "bar stuck against the figure and no gap between them. Also asked whether 101% "
           "is a value this tool should ever print.",
   cause="The percentage was formatted three different ways at sixteen call sites, and "
         "exactly one of the three reserved three cells for the number rather than four. "
         "Three fits the digits and nothing else, so the space disappears at the one "
         "reading a fixed width always gets wrong — the one at the top of the range, which "
         "is also the reading someone is most likely to be looking at.",
   fix="<code>theme.bar_pct</code>, one function, four cells, every call site through it.",
   why="101% is correct and worth keeping. Consumed memory is host memory backing the "
       "guest, and that includes the virtualisation overhead the guest never sees — so it "
       "genuinely exceeds the configured size, and a VM sitting a little over 100% is "
       "reporting something true about the host rather than a rounding fault. The bar is "
       "clamped so it cannot overflow its track; the figure is not clamped, because "
       "flattening it to 100% would hide the overhead that is the only reason to look.",
   tag="reported"),

 dict(n=202, area="Events", title="The one pane most likely to run past a screenful could not be paged",
   symptom="Reported: PageUp and PageDown do nothing in the events pane, and there is no "
           "way to search it.",
   cause="Self-inflicted, one fix earlier. The settings pane needed "
         "<code>can_focus = False</code> on its scroll container so the arrow keys would "
         "reach the cursor inside rather than being eaten by the scroller — and the same "
         "property was set on the events pane, which has no cursor and nothing else for "
         "the page keys to reach. A container that cannot take focus receives no keys at "
         "all, so a pane holding forty events scrolled only by mouse.",
   fix="The property is gone from this pane and the body takes focus on mount, which "
       "restores paging, Home and End. <code>/</code> opens a filter box — the same key "
       "the explorer uses — matching message, user and event type, with the title showing "
       "<code>n of m</code> so a filtered pane is never mistaken for an object with very "
       "little history. Enter moves from the box to the list.",
   why="A general lesson about a widget property applied by memory: right in the pane it "
       "was written for, wrong in the pane it was copied to, and the symptom is silence "
       "rather than an error. Testing it needed the fixture to grow an event manager — a "
       "collector that answers <code>RewindCollector</code> and <code>ReadNextEvents</code> "
       "like the real one — which then showed a second cut hiding in the same pane: the "
       "user column was elided at a fixed eighteen characters, rendering "
       "<code>administrator@cloud.zpod.io</code>, the account most events are recorded "
       "against, as <code>administrator@clo…</code>. It is now sized to the users present, "
       "capped at a third of the pane.",
   tag="reported"),

 dict(n=203, area="Shortcuts", title="The filter key was not a keystroke everyone has",
   symptom="Reported the day the events filter shipped: <code>/</code> does nothing. It "
           "works in the test harness, and it works on the author's keyboard.",
   cause="<code>/</code> is not a key on every layout. On AZERTY it is Shift over the "
         "colon key, and a terminal speaking the kitty keyboard protocol reports the "
         "physical key and the modifier rather than the resulting character — so a binding "
         "on <code>slash</code> is never matched. It had been the filter key on the list "
         "views since long before the events pane borrowed it, which means it had been "
         "quietly unavailable to the operator all along.",
   fix="<code>Ctrl+F</code> — the same physical keystroke on every layout — on both "
       "screens that have a filter box, with <code>/</code> kept as an alias where it does "
       "arrive. Advanced Search's <em>type · fields · sort</em> pane moves off "
       "<code>Ctrl+F</code> to <code>F9</code>, joining <code>F10</code> settings and "
       "<code>F12</code> logs: the function keys are the panes that configure what you are "
       "looking at, and that pane is one.",
   why="<code>Ctrl+S</code> was asked for and is the one control key that could not have "
       "it — it is submit in the deploy forms and save in the template forms, and a key "
       "meaning two things is the fault the keymap exists to prevent. The flow-control "
       "worry about <code>Ctrl+S</code> is not the reason: Textual clears "
       "<code>IXON</code> and <code>IXOFF</code> when it takes the terminal, precisely so "
       "<code>Ctrl+S</code> can be bound.<br><br>The lasting fix is not the key. An "
       "unmatched key produced no error, no beep and no log line, which is why this "
       "arrived as \"doesn't seem working\" rather than as a diagnosis — so a key that "
       "reaches the app unbound is now recorded at <code>DEBUG</code> with the name the "
       "app actually received, and the next layout mismatch is answerable from an "
       "<code>F12</code> paste. Only names longer than one character are logged: every "
       "printable key is its own name, so a password being typed into a field is a stream "
       "of single-character key events, and a diagnostic that recorded those would be "
       "worse than the bug it solves.",
   tag="reported"),

 dict(n=204, area="Events", title="A filter that hides rows still leaves you looking",
   symptom="Asked for, once the filter worked: mark what it matched.",
   cause="Not a fault — a filter half done. Removing the rows that do not match is the "
         "cheap half; on a wrapped three-line message the term is still somewhere in what "
         "is left, and finding it by eye is most of the work the filter was there to save.",
   fix="The query is marked wherever it lands, in the message and in the account both, "
       "since the filter matches on either and a mark in only one of two places reads as "
       "\"it is not in the other one\". Marked after the block is built rather than at "
       "every append site, so no renderer has to know about the filter.",
   why="Reversed onto the accent rather than recoloured. The message column already "
       "carries meaning in its colour — an error event is red — and a mark that repainted "
       "the text would take that away at exactly the moment the operator is looking "
       "hardest, which is a filter for the word that appears in the failure. Rich escapes "
       "the query before matching, so a bracket typed into the box is a bracket rather "
       "than an unbalanced pattern.",
   tag="reported"),

 dict(n=205, area="Performance", title="A host page spent five seconds asking one question at a time",
   symptom="Reported: selecting a host takes so long to load. Measured against a "
           "four-host provider vCenter: 5.7 seconds, and 5.6 of them on a second open "
           "with every cache already warm.",
   cause="pyVmomi fetches properties lazily. <code>obj.key</code> reads as an attribute "
         "and is a SOAP round trip; so is <code>obj.config</code>, and so is the "
         "<code>.config</code> of the switch that one returns. <code>hostinfo.gather</code> "
         "walked the portgroup rows doing all three per portgroup — 99 round trips at "
         "~40 ms, serial, on a vCenter with thirty-three portgroups — and the evacuation "
         "pre-flight read <code>config.hardware.device</code> once per running VM for "
         "thirteen more. 116 round trips, 112 of them avoidable. Caching did not help and "
         "could not: the row cache held the rows, and the cost was in touching the "
         "managed objects inside them.",
   fix="The collector already crossed the wire for every portgroup in one call. "
       "<code>key</code> joins the properties it asks for, the uplink test reads the "
       "<code>config.uplink</code> the same batch already returns rather than "
       "interrogating the switch, and the device lists for every running VM come back in "
       "one <code>collect_for</code>. 116 round trips became 15 cold and 3 warm; 5.7 s "
       "became 0.78 s cold and 0.32 s warm.",
   why="It was found by instrumenting the wire rather than the code. Spans in our own "
       "call sites measure only the calls our own code knows it is making, and every one "
       "of these was an attribute access — invisible to any amount of instrumenting "
       "<code>Session</code>. Patching pyVmomi's stub named each fetch by managed-object "
       "type and property, which turned \"the host page is slow\" into \"33 × "
       "DistributedVirtualPortgroup.key\" in one run. The telemetry stayed: every page "
       "logs its round-trip count at <code>INFO</code> and its full span table at "
       "<code>DEBUG</code>, because a page that spends two seconds in one call and a page "
       "that spends two seconds in fifty need opposite fixes and a stopwatch cannot tell "
       "them apart. The same sweep measured every other page and found the same shape "
       "elsewhere — a VM page fetches <code>VirtualMachine.config</code> eight separate "
       "times for one render, and a vApp reads <code>runtime</code> once per child VM.",
   tag="reported"),

 dict(n=206, area="Performance", title="pyVmomi has no property cache, so the pages built one",
   symptom="With the host page fixed, the same instrumentation was pointed at every other "
           "page. A VM page fetched <code>VirtualMachine.config</code> <em>eight separate "
           "times</em> for one render; a vApp read <code>runtime</code> once per child VM "
           "and <code>name</code> once per child again; every page with alarms on it "
           "resolved each alarm definition and each entity name one at a time.",
   cause="The same root as the host page, in four more places. A property read is a round "
         "trip and the next read of the same property is another one, so any page whose "
         "blocks each reach for <code>config</code> pays per block.",
   fix="<code>Session.prefetch</code> returns the managed object wrapped in a cache that "
       "reads each property once, seeded from a single batched call with the properties "
       "that page is about to want. No renderer changed: they still write "
       "<code>vm.config.hardware.device</code> and mean it — what changed is that the "
       "second one to write it does not pay again. vApp members and alarm definitions are "
       "batched outright, and definitions are cached for the session, since they are "
       "vCenter-wide objects that a page does not change by looking at one.",
   why="Per build and discarded with it, so <code>r</code> genuinely re-reads. The wrapper "
       "caches properties and never methods — a cached <code>PowerOn</code> would be a "
       "genuinely alarming object. Across the pages: VM 24 calls to 10, template 27 to "
       "15, vApp 17 to 3, vCenter 10 to 7, cluster 10 to 6, datacenter 5 to 2.",
   tag="reported"),

 dict(n=207, area="Performance", title="The page paints before it asks anything",
   symptom="Even at a third of a second, a page that is blank until it is complete is "
           "hostage to its slowest block — and the blocks that are slow are the ones "
           "outside this tool's control: a vCenter under load, a host that will not answer.",
   cause="One pass. Everything was built on a worker and painted at the end, so the "
         "properties the list query had <em>already collected</em> — state, hardware, "
         "utilisation, capacity — waited behind a round trip that had nothing to do with "
         "them.",
   fix="Two passes. The first runs on the UI thread and draws what needs no round trip; "
       "the worker then replaces it with the complete page. No second renderer was "
       "written: the first pass is the same one, run with the managed object withheld — "
       "every builder already has that path, because a row can legitimately arrive "
       "without a live object, so the fast pass cannot drift from the real page. It "
       "<em>is</em> the real page, minus what needs the wire.",
   why="Two things had to be true and neither was, at first. The blocks it draws must be "
       "a prefix of the full page in the same order, or the second paint reflows what the "
       "reader has started reading — and the bars did exactly that, because painting into "
       "an empty scroll container makes a scrollbar appear and takes a column away from "
       "what the second pass measures; both passes now size from one measurement taken "
       "before either. And the first pass must touch nothing, which withholding the "
       "object does not achieve: the maintenance pre-flight reads the cluster and every "
       "VM on the host without needing the host object at all. <code>rows_for</code> now "
       "has a thread-local cache-only mode the first paint runs inside — it answers from "
       "a warm cache and returns nothing rather than building a cold one. The test that "
       "guards this passed with the guard removed twice before it was written honestly: "
       "the fixture answers most types from a table without reaching its collector, so "
       "counting collector calls proved nothing. It counts cache <em>builds</em> now.",
   tag="reported"),

 dict(n=208, area="Performance", title="A cache is safe to read through and must never be sent",
   symptom="Reported one page after the cache shipped: a VM's UTILISATION block read "
           "<code>counters unavailable: For \"entity\" expected type ManagedObject, but "
           "got Cached</code>.",
   cause="The read-once wrapper was handed to <code>QueryPerf</code> as the entity to "
         "query. pyVmomi type-checks the arguments of everything it serialises, so a "
         "wrapper that reaches a request fails at the boundary — at runtime, on whichever "
         "page happens to ask for a counter, which is why it survived a green suite and a "
         "live sweep of every page type. The sweep counted round trips; it did not read "
         "what was drawn.",
   fix="<code>unwrap</code>, applied where an object becomes part of a request rather "
       "than in each caller: the perf query builds every counter spec on every page in "
       "one place, and the batched collector is the other. A caller holding a page's "
       "object should not have to know which of the two it is holding.",
   why="The lesson is about the shape of the wrapper, not the two call sites. Anything "
       "that stands in for a managed object has a boundary where the real one is "
       "required, and a boundary that is only enforced at runtime by a library will be "
       "found by an operator rather than by a test. So the regression test checks the "
       "class rather than the instance: it puts a wrapper through both entry points and "
       "asserts nothing wrapped comes out. Writing it honestly took two attempts — the "
       "first watched a fixture subclass's front door, which by construction only ever "
       "sees what the caller passed, and the second needed a real "
       "<code>vim.VirtualMachine</code> because pyVmomi rejects a stand-in one layer "
       "before the code under test.",
   tag="reported"),

 dict(n=209, area="Performance", title="A dark terminal for a second before the app appeared",
   symptom="Reported: the initial launch is slow — a dark screen for about a second "
           "before anything populates.",
   cause="The explorer read the whole inventory in <code>on_mount</code>. Nine batched "
         "calls, each a <code>CreateContainerView</code> / "
         "<code>RetrievePropertiesEx</code> / <code>Destroy</code> triple at roughly "
         "110 ms against a provider vCenter, one after another — and the header, the view "
         "bar, the key hints and the pane borders, none of which owe the vCenter "
         "anything, waited for all of it.",
   fix="The same split the detail pages got: the frame is composed and painted at once, "
       "the tree pane says it is loading, and a worker reads the inventory and hands back "
       "data for the interface thread to draw. Not one widget is touched off-thread — "
       "Textual owns its node tree from the thread that runs the app. Layout on screen "
       "went from 1173 ms to about 40.<br><br>The reading itself was then overlapped. The "
       "nine queries are independent and were serial; <code>inventory.prime</code> issues "
       "them through a pool of five and finishes them one at a time, because finishing "
       "writes the session's shared path index. Measured in isolation: 1437 ms serial, "
       "~510 ms overlapped, with the object set and every property identical across "
       "repeated runs.",
   why="In the app the overlap is worth about 20%, not the 2.8× the isolated benchmark "
       "showed, and the telemetry says why: the wire total goes <em>up</em> under "
       "concurrency (five requests contending on one vCenter) while the wall clock comes "
       "down, and several types issue further calls while being finished — a portgroup "
       "needs its switch names, a pool needs the vApp list — which are still serial. A "
       "single traversal spec would answer every type in one call and was prototyped: "
       "176 ms and 130 objects against 27 calls and a second. It was not shipped. It "
       "returned 39 VMs where the container views return 79, because vApp children are "
       "not reached by the obvious traversal — and an inventory tool that silently omits "
       "half the VMs is a worse fault than a slow one. The prototype and its count are "
       "kept as the note for whoever finishes it.",
   tag="reported"),

 dict(n=210, area="Lifecycle", title="Four behind says how many, not how long",
   symptom="Asked for: expand the update row to see every release and its date. And: what "
          "else is in the virten feed — is there a release-notes link — with a way to copy it.",
   cause="Not a fault. The row answered the question it was asked and stopped one short "
         "of the one anyone asks next.",
   fix="<code>space</code> on either page that shows an update lists every release "
       "published on that line since the one running, newest first, each with its date. "
       "The key is not new: <code>space</code> is already <em>expand this section</em> on "
       "the datastore page, and the hint sits on the row it applies to, which is where "
       "that page puts its own. <code>Ctrl+Y</code> gains the update's entries.",
   why="The count alone cannot answer the question anyone asks next. Four releases across "
       "four months is a patch window; four across four years is a conversation with "
       "somebody, and the summary line reads identically in both cases.<br><br>"
       "The two feeds turned out not to be the same shape, and neither is a subset of the "
       "other. Every one of the 363 vCenter releases carries a "
       "<code>releaseNotes</code> URL; not one of the 393 ESXi releases does. What ESXi "
       "carries instead is better for this tool anyway — <code>imageProfile</code> and "
       "<code>patchRelease</code>, which are strings you type into <code>esxcli software "
       "profile update</code> and into a baseline, rather than a page you read. So the "
       "yank menu offers each product what it actually publishes rather than the "
       "intersection, and never offers an empty row: copying nothing while saying it "
       "copied is worse than not offering it.<br><br>"
       "The footer was the one thing that had to be given up. Adding <code>space release "
       "history</code> to it pushed <code>^K search</code> and <code>esc/q/← back</code> "
       "off the end of a 110-column terminal — a footer that promises less is worse than "
       "one that says less, and the row's own hint was already saying it.",
   tag="reported"),

 dict(n=211, area="Lifecycle", title="The page named the release it was offering, not the one running",
   symptom="Reported: the release name is missing for the current vCenter and ESXi. The "
           "update row said <code>vCenter Server 8.0 U3j</code>; the version row above it "
           "said <code>8.0.3   build 24674346</code>.",
   cause="The feed was only ever consulted about what is <em>newer</em>. The running build "
         "was printed from the properties vCenter reports about itself, and vCenter does "
         "not know it is U3e — it knows 8.0.3 and a build number.",
   fix="<code>lifecycle.version_text</code> names the running build when the feed knows "
       "it, on both pages through one function — the two version rows were assembled "
       "separately and would have gained the name separately, which is how two pages "
       "answering one question drift into two answers. On the reported vCenter: "
       "<code>8.0.3   build 24674346   (vCenter Server 8.0 U3e)</code> — parenthesised "
       "and in the muted grey, because it is a gloss on the build number rather than a "
       "second fact, and the two rendered at equal weight read as two things.",
   why="<code>Update.current</code> already held this and could not serve it: it exists "
       "only when there <em>is</em> an update, and a fully patched vCenter is exactly the "
       "one whose release name is worth stating — it is the answer to \"which one are we "
       "on\", asked of the machine that has nothing to report. A build the feed has never "
       "heard of, an OEM image or a feed not yet fetched, falls back to the bare number "
       "rather than to an empty column.",
   tag="reported"),

 dict(n=212, area="Host detail", title="Twenty-six rows that differed only in a hex string",
   symptom="Reported from a production host: the storage devices section does not show "
           "much interesting at first glance. And: what is the \"unknown\" on the storage "
           "adapters?",
   cause="Every device row was <code>&lt;74 characters of hex&gt;   1788 GB  SSD  Local "
         "NVMe Disk (&lt;the same 74 characters&gt;)</code>. The bracketed half repeated "
         "the row's own label; the other half was three words for what the media flag, "
         "the locality flag and the adapter say precisely. And the identifier, being the "
         "longest label in the section, set the label column's width — so the only "
         "readable columns were pushed to the right of everything.<br><br>"
         "The <code>unknown</code> is the API's own default. <code>status</code> is only "
         "populated for adapter classes that have a link to have a state — Fibre Channel "
         "and iSCSI. Checked across two independent production estates: every adapter on "
         "every host reports it, SATA, PCIe and parallel SCSI alike. Twenty-six rows "
         "reading \"unknown\" on a healthy host is not a status, it is a rumour.",
   fix="The device rows lead with what is read and end with what is copied: size, media, "
       "vendor and model, firmware, the adapter it hangs off, local or shared, then the "
       "identifier in full and never shortened, because that is what goes into "
       "<code>esxcli storage core device list -d</code>. The adapter rows carry the "
       "driver, the protocol and how many devices are behind them, which is the join "
       "between the two sections and the question a storage section exists to answer. "
       "Status is shown only when the adapter reports one.",
   why="The relation was in the payload the whole time. <code>scsiTopology</code> comes "
       "back with the rest of the storage config — adapter to target to LUN — and it is "
       "the only place the edge exists, since a device does not name its adapter. No "
       "extra call.<br><br>Driver and firmware versions came out of the same review: a "
       "physical NIC carries <code>driverVersion</code> and <code>firmwareVersion</code>, "
       "and a device carries its firmware as <code>revision</code>. Those are the lines "
       "an operator otherwise opens an ssh session to read, and on the reported host they "
       "immediately showed two of four NICs a firmware revision behind the other two. An "
       "adapter has no driver version anywhere in the API — only the driver's name — so "
       "that column says the protocol instead of inventing one.",
   tag="reported"),

 dict(n=213, area="Templates", title="The catalog claimed a template it had never synced",
   symptom="Reported: the template manager shows <code>zbox-13.5</code> as synced on "
           "the provider environment, but it is in the wrong folder — it should not detect it.",
   cause="Four places asked \"is this template here?\" by comparing names across the whole "
         "inventory. On the reported vCenter an unrelated <code>zbox-13.5</code> lived "
         "under <code>zPodFactory/zPods-lab/components-staging</code>, built by something "
         "else entirely, while this environment's template folder — "
         "<code>vm/zcli-templates</code> — did not exist at all.",
   fix="One resolution, used everywhere: the folder <em>sync would put it in</em>, per "
       "environment, with <code>$dc</code> expanded — the same function sync itself uses. "
       "A path match, not a prefix: neither <code>zcli-templates-old/zbox-13.5</code> nor "
       "<code>zcli-templates/archive/zbox-13.5</code> is the file in question. Where a "
       "same-named template does exist outside the folder the manager says <em>elsewhere</em> "
       "rather than showing a bare dash, because a dash beside something the operator can "
       "see in the vSphere client reads as a bug in this tool.",
   why="Reading it wrong was the small half. <code>unsync</code> destroys whatever that "
       "lookup returns, and the manager offers it on <code>d</code> — so the tool was one "
       "keystroke from deleting another team's template, with a confirmation that named "
       "only a template name it had no right to. The deploy picker had the same fault "
       "from the other end: it would have deployed a build nobody asked for because the "
       "names matched.<br><br>Two things fell out of fixing it. The demo fixture kept its "
       "templates in <code>vm/Templates</code>, a folder this tool never chooses, so the "
       "demo could not show a synced template once the check was honest — they live where "
       "a default install syncs them now. And when the folder cannot be resolved at all — "
       "no config, or a session that cannot name its datacenter — the match falls back to "
       "the name, because a tool that finds nothing after failing to read a setting would "
       "offer to re-upload a gigabyte over something already there.",
   tag="reported"),

 dict(n=214, area="Tasks", title="One field this app never reads lost the whole task",
   symptom="Reported from a production vCenter: four Content Library sync tasks had just "
           "run and none of them appeared in the Tasks view.",
   cause="They were in <code>recentTask</code> — the read of them failed. A library sync "
         "puts a <code>ContentLibrary</code> reference in <code>TaskInfo.entity</code>; "
         "that is a vAPI type and pyVmomi's vim25 map has no class for it, so "
         "<code>task.info</code> raised <code>KeyError: 'ContentLibrary'</code> while "
         "deserialising a field this app never reads. The <code>except: continue</code> "
         "around the read then dropped the entire task, silently. The live watcher was "
         "never affected because it had always asked the property collector for "
         "individual paths — so the first paint lost them and nothing afterwards put them "
         "back.",
   fix="The initial read goes through the property collector too, asking for the same "
       "eleven paths the watcher asks for, from one shared list. A path that is a string "
       "is a string; nothing has to know what a ContentLibrary is. It is also one round "
       "trip for every task rather than one each.",
   why="Two lists of the same fields, in two functions, is how a view comes to show one "
       "thing on opening and another the moment anything changes; they are one list "
       "now, with a test that fails if they diverge.<br><br>"
       "A second finding, which is not a fault: those four tasks are gone from the "
       "vCenter twenty minutes later. <code>recentTask</code> is a short rolling window, "
       "and the task <em>history</em> collector does not have them either — six hours of "
       "history on that vCenter returns two VM operations and no library syncs at all, "
       "because vAPI tasks are not recorded there. So the fix restores them for as long "
       "as vCenter itself keeps them, which is what the vSphere client shows, and no "
       "longer.",
   tag="reported"),

 dict(n=215, area="Errors", title="A refusal printed as eleven lines of wire structure",
   symptom="Reported from a limited account on a production vCenter: stopping "
           "<code>TSM-SSH</code> is denied, exactly as it should be, and the refusal came "
           "out as <code>stop TSM-SSH failed: (vim.fault.NoPermission) {</code> followed "
           "by ten more lines — in a one-line result bar.",
   cause="<code>str()</code> on a pyVmomi fault prints the VMOMI structure: "
         "<code>dynamicType = &lt;unset&gt;</code>, an empty "
         "<code>faultMessage</code> array and the rest of the scaffolding around the one "
         "sentence that matters. Seven places formatted an exception that way, because "
         "<code>{exc}</code> is the obvious thing to write and is right for every "
         "exception that is not a vSphere fault.",
   fix="One translator, used at all seven. Every <code>MethodFault</code> carries "
       "<code>msg</code> — vCenter's own localised sentence, better than anything this "
       "tool would compose — and that is what goes on screen. <code>NoPermission</code> "
       "gets more: it names the privilege the account is missing, from "
       "<code>privilegeId</code> or from the per-entity <code>missingPrivileges</code> "
       "breakdown, so the refusal reads <em>permission denied — this account is missing "
       "Host.Config.Settings</em>. That is a thing an operator can ask for by name; "
       "\"denied\" is not.",
   why="A translator, not a filter. Anything that is not a vSphere fault comes back "
       "exactly as it was, because swallowing the text of an unexpected error would be "
       "worse than an ugly one — that text is the only clue there is. A fault with no "
       "message at all falls back to its own class name, spaced and lowered "
       "(<code>not found</code>, <code>invalid power state</code>), which is still a "
       "phrase rather than a struct. The regression test drives the pane it was reported "
       "on and asserts the result bar holds one line, no <code>vim.fault</code>, and the "
       "privilege by name.",
   tag="reported"),

 dict(n=216, area="Shortcuts", title="Two keys advertised on every screen that nothing had bound",
   symptom="Reported: Advanced Search shows <code>y</code> and <code>Y</code> to yank, "
           "and they do not work — its filter box is always focused, so pressing either "
           "just types a letter into it.",
   cause="The identifier line hardcoded <code>y yank path  Y yank moref</code> into its "
         "own render, so it appeared on the explorer, every list view and Advanced Search "
         "alike. Nothing had bound either key since <code>Ctrl+Y</code> replaced them with "
         "a pane listing everything copyable — the four <code>action_yank_*</code> methods "
         "behind them were dead code reachable from nothing. Worse than stale: "
         "<code>y</code> <em>does</em> mean something in this app. It is <em>yes</em> on "
         "a confirmation.",
   fix="The line shows the moref and the path and no keys at all; the footer of every "
       "screen that shows it already names <code>^Y identifiers</code>, and a hint in two "
       "places is a hint that goes stale in one of them. The dead actions are gone, the "
       "help overlay's row for them is gone, and the log viewer's lone <code>y</code> — "
       "the last bare letter that copied anything — is <code>Ctrl+Y</code> like "
       "everywhere else.",
   why="The sweep found two more. The explorer's footer had promised <code>g related</code> "
       "since it had a footer, with nothing bound: it is bound now, to the same rule the "
       "detail page uses rather than a second implementation. And "
       "<code>docs/shortcuts.md</code> still listed <code>Ctrl+L</code> as a global key "
       "for a log pane that was replaced by <code>F12</code>.<br><br>"
       "The test that exists to catch exactly this had been passing throughout, and the "
       "reason is the interesting part. It visited two screens, read one widget class, "
       "and — fatally — treated every letter in the object-action table as bound on every "
       "screen. <code>g</code> is an object action, so the explorer's promise looked "
       "kept. It walks eleven surfaces now, resolves keys against the app, the screen and "
       "the widgets actually on it (<code>Enter</code> on the explorer is bound by the "
       "tree, not the screen), and counts the action letters only inside the actions "
       "pane. Reverting either fix now fails it.",
   tag="reported"),

 dict(n=217, area="Layout", title="The skeleton existed and half the panes fought it",
   symptom="Reported: the popups need decent padding on the title, the header and the "
           "bottom — and they should not take the whole terminal. The migration wizard "
           "filled a 200-column screen.",
   cause="There was one skeleton and several panes declared their way out of it. The "
         "confirmation — the pane an operator sees most — drew a round amber border with "
         "the action in the border title. The prompt drew a darker title bar and a "
         "<code>border-top</code> on its footer that no other pane has. Settings "
         "re-declared the border, background, width and padding, and was the only popup "
         "in the app with a different outline. Help, copy and the palette each set "
         "<code>padding: 0</code> over the skeleton's spacing. And width was per-pane by "
         "design — 54, 64, 76, 78, 84, 86, 88, 92, and for the wizard nothing at all, "
         "which means all of it.",
   fix="Padding and width move into the skeleton. Two cells either side on the title, the "
       "body and the footer, and a line of air above and below the content. Width is "
       "<code>auto</code> between a floor of 52 and a ceiling of 96 — not a percentage, "
       "because a popup on an ultrawide terminal should not be an ultrawide popup: long "
       "lines are harder to read, and the pane behind it is context worth leaving "
       "visible. The wizard now measures 94 at every terminal width from 100 to 300, and "
       "78 at 80. Two panes keep a different ceiling and say why — a confirmation is a "
       "sentence and stays narrow, a log line carries four fields and gets 120.",
   why="The exceptions were not carelessness; each was a local decision that looked right "
       "in its own file. That is exactly why the rule cannot live in nine files. The "
       "confirmation's amber survives — on the title bar rather than the border, so the "
       "warning is in the colour and the shape is everybody's.<br><br>"
       "The check is a test that measures the composed screens rather than reading the "
       "stylesheet: nine popups, opened on a deliberately wide terminal, asserted to "
       "share one padding and to stay under a ceiling. Reverting the width rule fails it "
       "with the four panes that go greedy named.",
   tag="reported"),

 dict(n=221, area="Inventory", title="The TUI held four vCenters at once and the CLI took one",
   symptom="Asked whether <code>host list</code> could run across every environment. It "
           "could not: <code>find --all-envs</code> was the only cross-environment mode "
           "in the CLI, and it reads cached indexes from disk rather than answering live.",
   cause="Nothing structural — <code>-e</code> resolved to exactly one environment and "
         "every listing asked the context for <em>the</em> session. The TUI has held "
         "several sessions since the explorer grew a root per environment.",
   fix="<code>-e cloud,timetest</code> on any list view, and <code>--all-envs</code> for "
       "all of them, live. An <code>ENV</code> column comes first — it is what makes two "
       "identically named objects different, and reading it after the name is reading it "
       "too late — and <code>--json</code> payloads carry an <code>env</code> field, "
       "because a moref is unique within one vCenter and not across four. An environment "
       "that will not answer is a warning beside the table; all of them failing is an "
       "error, because an empty table and exit 0 tells a script the inventory is empty.",
   why="Reported the moment it shipped: <em>I couldn't find the --all-envs</em>. It was "
       "there, and only after the subcommand — while <code>-e</code>, the flag it "
       "belongs beside, is global. Typing it where <code>-e</code> goes failed with "
       "<em>no such option</em>, which reads as a missing feature rather than a "
       "misplaced word. It is accepted in both positions now, which is the same lesson "
       "the keymap rules make for the TUI: a thing that works in one place and not the "
       "obvious neighbouring one is a defect, not a preference.<br><br>"
       "The listing body was lifted out of the command and run once per environment, "
       "rather than written a second time — four environments run the same filtering the "
       "one always did.<br><br>"
       "Three decisions are safety rather than feature. <code>-e a,b</code> on a command "
       "that <em>acts</em> is refused outright: <code>vm rm -e cloud,timetest zbox-01</code> "
       "has no sensible meaning and quietly taking the first is how the wrong vCenter "
       "gets changed. An unknown name is a usage error before anything connects, not an "
       "\"unreachable\" that sends the operator to inspect a vCenter that was never the "
       "problem. And the warning prints to stderr, because under <code>--json</code> "
       "stdout is a payload someone is piping into jq.<br><br>"
       "Two tests were wrong first. The refusal test passed against a harness that had "
       "stubbed <code>Ctx.session</code> — the very method holding the refusal — so the "
       "harness now stubs the network and nothing else. And the unreachable-environment "
       "test passed with the warning deleted, because the log line says "
       "\"b unreachable\" too; it asserts on the printed line now.",
   tag="reported"),

 dict(n=253, area="Network", title="Which portgroup is this leg on, and put it on that one instead",
   symptom="<em>Add a \"Modify NIC connection\" action on `x`: a pane showing every NIC "
           "with its MAC and current portgroup, the portgroups available from the VM\'s "
           "location, and apply.</em> Then, on seeing it: <em>a green indicator rather "
           "than \"on this one now\", a filterable list open by default so I can type the "
           "portgroup name, and call it \"connect to\" rather than \"move to\".</em>",
   cause="The operation existed on both surfaces — <code>vm net set</code> and "
         "<code>ops.set_network</code> — and neither surface would tell you what to pass "
         "it. Which portgroups a VM may use is a question about its <em>host</em>, and "
         "answering it meant reading a network list and knowing which entries were "
         "uplinks.",
   fix="<kbd>x</kbd> <kbd>w</kbd>: the NICs with MAC, portgroup, backing kind and "
       "connected state, then the portgroups that VM\'s host can see — filtered as you "
       "type, with a green dot on the one the NIC is on now. <code>vm net targets</code> "
       "prints the same list from the same function.",
   why="The list is the host\'s, not the vCenter\'s: a portgroup on a switch this host is "
       "not attached to is accepted by <code>ReconfigVM_Task</code> and then leaves the "
       "guest on a network with no uplink. Uplink portgroups are excluded for a sharper "
       "version of the same reason — they are on every host\'s list and are never "
       "somewhere a VM goes.<br><br>"
       "The key is <kbd>w</kbd>, not the obvious <kbd>n</kbd>. <kbd>n</kbd> was <em>new "
       "snapshot</em> before snapshots were taken off this surface, and two tests exist "
       "to keep that association dead; both fired, which is exactly what they are for. "
       "Moving a NIC to the portgroup it is already on is a no-op with a notification "
       "rather than a reconfigure — the task, the lock and the event-log line cost "
       "something and buy nothing.<br><br>"
       "Two guards earned their keep. The live test skipped on a lab with one portgroup, "
       "so it now creates a second — run-prefixed, removed in a <code>finally</code>, and "
       "asserted gone — which caught its own teardown moving the NIC back to the wrong "
       "list and leaving a portgroup behind. And <code>self.query = \"\"</code> shadowed "
       "Textual\'s DOM lookup for the third time: the guard against exactly that reads a "
       "hand-written list of modules, and this pane was written after it. It walks the "
       "package now.<br><br>"
       "<strong>Verified by hand on a real vCenter, on a scratch VM:</strong> nic0 moved "
       "<em>VM&nbsp;Network&nbsp;(dvpg) → a standard portgroup → back</em>, each step "
       "driven through the pane — Enter, four typed letters, Enter — and each result read "
       "back from vCenter rather than from the pane\'s own copy. That crossed backing "
       "types in both directions, which is the case <code>set_network</code> exists for: "
       "build the wrong backing object and vCenter accepts the reconfigure and does "
       "nothing. The VM came back on the same MAC with its address intact, and the "
       "temporary portgroup was removed.<br><br>"
       "Both labs have exactly one portgroup per host, which is why there was a temporary "
       "one to make at all — and why the automated live test creates its own rather than "
       "skipping. A pane that lists the right things and applies nothing looks identical "
       "in a screenshot.",
   tag="reported"),

 dict(n=252, area="Events", title="Forty events, and no way to ask for the forty-first",
   symptom="<em>How do I increase the pagination for the `v` events pane? I see 40 by "
           "default and would like a way to increase it in the TUI dynamically. Suggest a "
           "proper way of handling this.</em>",
   cause="The pane read a fixed forty and said nothing about it, which is the part that "
         "makes it a problem rather than a default: a list that stops at forty with no "
         "count and no marker is indistinguishable from an object that stopped happening "
         "forty events ago.",
   fix="Three ways to get more, in the order somebody reaches for them. Scrolling to the "
       "bottom loads the next page by itself; <kbd>+</kbd> and <kbd>-</kbd> step a ladder "
       "of round numbers — 40, 100, 250, 500, 1000, 2000, 5000 — and the size it starts "
       "at is a setting on <kbd>F10</kbd>. The title says <em>100 read · + for more</em>, "
       "or <em>all 20</em> when that is the whole history.",
   why="The keys were not a free choice: <kbd>+</kbd> and <kbd>-</kbd> already adjust the "
       "amount of what you are looking at in the log viewer and in Settings, so here they "
       "adjust events. A new key for the same idea is how a keymap becomes a list of "
       "special cases.<br><br>"
       "A ladder rather than doubling because the number is read off a footer and picked: "
       "<em>500</em> is a decision where <em>640</em> is arithmetic. <kbd>-</kbd> narrows "
       "without a round trip — the events are already in hand, and going back to the "
       "vCenter to show fewer of them would be a round trip for nothing.<br><br>"
       "The end of the history is the case worth getting right. A read that comes back "
       "shorter than it asked for is the end, and without noticing that the footer offers "
       "more forever and every arrival at the bottom re-reads a bottom that cannot move — "
       "so the key goes inert and the title switches to <em>all n</em>. Five mutations "
       "were tried against this, including deleting the scroll-to-bottom handler and "
       "making <kbd>-</kbd> re-read; all five were caught.<br><br>"
       "The first version started at forty and was told, correctly, that forty is not a "
       "number worth offering: a login and its logout are two events, so an hour of "
       "somebody working through the client is gone before anything interesting is on "
       "screen. A hundred is the default <em>and</em> the floor — the settings pane will "
       "not go below it, and a config saved with the old forty is raised on load rather "
       "than honoured, since the people who never touched the setting are exactly the "
       "ones who would be left on it.",
   tag="reported"),

 dict(n=251, area="CLI", title="The question is asked of the estate, not of a box",
   symptom="<em>Add many CLI samples with `-e \"cloud, timetest\"` to the website — "
           "checking updates on vCenter and ESXi, checking a VM, an IP, a MAC address.</em>",
   cause="The multi-environment work had landed but the page still showed every example "
         "against one vCenter, which is not how any of these questions get asked. Nobody "
         "wonders whether <em>this</em> box has the VM; they wonder which of the four "
         "does.",
   fix="A worked block of four: the update check across two vCenters at once, the VM by "
       "name, the same lookup by address, and by MAC — in full or by the last three "
       "octets, which is what a switch port shows you.",
   why="Writing them was worth more than the samples. The summary line under a search "
       "read <em>1 matches in 1 groups</em>: what a format string writes and nobody says, "
       "on the last line the reader looks at. Fixed, and asserted.<br><br>"
       "The samples are a test as well as a page. An address off a firewall log and a MAC "
       "off a switch port are what an operator has in their hand when they go looking, "
       "and neither is the name of anything — so the test asks for both across two "
       "environments and checks the <em>other</em> environment's VM is not in the answer, "
       "since a search that matches everything looks exactly like a search that works.",
   tag="reported"),

 dict(n=250, area="CLI", title="One flag took a comma, its neighbour refused it, and the website showed neither",
   symptom="<em>Add tests with variations of fields and sections, and add many more CLI "
           "examples to the website.</em>",
   cause="Three flags take a set of values — <code>--fields</code>, <code>--section</code> "
         "and <code>--show</code> — and each had learned to parse one separately. "
         "<code>--fields</code> took <code>a,b</code> from the start, <code>--section</code> "
         "was taught it two issues ago, and <code>--show</code> still answered "
         "<em>--show does not offer: tags,ip</em>, which reads as broken rather than as "
         "different. And the website documented almost none of it: no "
         "<code>--fields</code>, no <code>--show</code>, no multi-environment example, no "
         "activity, no inspect.",
   fix="One <code>listed()</code> splitter behind all three, and five worked example "
       "blocks on the site — shaping a listing, shaping a search into a table, several "
       "vCenters in one answer, what happened to an object, and the raw object.",
   why="The tests are the substance here, and they are written as <em>variations</em> "
       "rather than as one happy path each: every type is asked what sections it has and "
       "then asked for each of them in turn, since the list is generated per object and a "
       "section that only exists on a powered-on VM is exactly where a per-type "
       "difference hides. The same for the set-flags: <code>a,b</code>, <code>\"a b\"</code> "
       "and <code>-x a -x b</code> are asserted to be one request on all three, the "
       "question-mark listing is asserted on each, and an unknown value mixed into a good "
       "list is asserted to fail rather than to be dropped — a table that succeeded with a "
       "column missing is read as an answer.<br><br>"
       "Every example on the page is a real capture, and the documentation test from the "
       "previous issue holds them to it: the command must parse against the real tree and "
       "every <code>jq</code> field must exist in the real payload. Writing them found one "
       "of its own — the unknown-field error lists thirty-four available fields, not the "
       "one-line hint the first draft of the example invented.",
   tag="reported"),

 dict(n=249, area="CLI", title="A flag that was accepted, ignored, and looked like it had worked",
   symptom="<em>`--all-envs updates` answered for one environment and "
           "`-e cloud,vcf910400 updates` was refused. All commands should work with "
           "`-e env1,env2` and `--all-envs`, and there seem to be a lot of missing tests "
           "to verify those work in CLI mode.</em> Separately: <em>the event lines are "
           "completely truncated in CLI mode, this should never happen.</em>",
   cause="The fan-out across environments was written for the list views and lived in "
         "their module, so every command written afterwards either reimplemented it or "
         "quietly did not have it. `updates` took `--all-envs`, ignored it, and printed a "
         "confident table for one vCenter — the worst of the three possible behaviours, "
         "because it looked like an answer. And the events listing cut each message at "
         "eighty-eight characters, a number with no relation to the terminal it prints "
         "on; the detail pane had been fixed of exactly this and the two surfaces had "
         "drifted into disagreeing about what an event says.",
   fix="The fan-out moved to <code>cli/across.py</code> and <code>updates</code> uses it, "
       "with the environment column every other multi-environment listing has. "
       "<code>Ctx.env_names()</code> resolves both spellings in one place. Events and "
       "task errors wrap instead of being cut, through the same renderer the pane uses.",
   why="The test is the point of this one. It enumerates the command tree and runs every "
       "reading command against two stub environments in both spellings, asserting each "
       "answers for both and labels its rows — the flag <em>existing</em> proves nothing, "
       "which is precisely how this shipped. A command added tomorrow fails it until it "
       "is classified as reading or acting, and the acting half has its own test: "
       "<code>vm off -e a,b</code> must refuse rather than pick one, because \"power this "
       "off in both vCenters\" is not something to resolve by guessing.<br><br>"
       "The wrapping fix found a second thing: the demo fixture's event collector "
       "returned its first page on every read, which is indistinguishable from a real "
       "collector until something reads twice.",
   tag="reported"),

 dict(n=248, area="CLI", title="Four reports from one page of examples, and none of the examples ran",
   symptom="<em>`events -n 4000` crashed. `vm list --json` — copied from the website — "
           "said \"No such option: --json\". `-e a,b,c find vcsa` was refused. "
           "`--all-envs find vcsa` searched one vCenter. Things on the website should "
           "reflect current commands and should all be working.</em>",
   cause="Four faults with one thing in common: nothing ever ran the documented lines. "
         "<code>ReadNextEvents</code> takes at most a thousand and <em>refuses</em> a "
         "larger request rather than clamping it. Click binds an option to the command it "
         "precedes, so a global written after the subcommand is genuinely not that "
         "command's. <code>find</code> never took a comma list — the multi-environment "
         "path was built for the list views and search, the command most worth pointing "
         "at four vCenters, was left behind. And <code>find</code> declares its own "
         "<code>--all-envs</code>, so the flag in the global position set the global and "
         "left the command's copy false.",
   fix="A paged read; global options hoisted to the front wherever they are typed; "
       "<code>find</code> on the same multi-environment path as the listings, with an "
       "environment column; and both spellings of <code>--all-envs</code> meaning one "
       "thing. Two tests now walk every documented command line in the README and both "
       "generated pages against the real command tree, and every documented "
       "<code>jq</code> filter against the real payload.",
   why="The hoisting has a trap in it worth naming: several commands declare an option "
       "that is also global, and one of them means something else by it — "
       "<code>env add --insecure</code> records that <em>that environment</em> has a "
       "self-signed certificate, where the global means \"skip verification this run\". "
       "Hoisting it would have stored the wrong environment and turned verification off "
       "besides. So a flag the target command declares stays exactly where it was typed, "
       "and a test drives every such pair.<br><br>"
       "The documentation tests found what the report implied: the jq filter named "
       "<code>.power</code> and the field is <code>pwr</code>, the README described "
       "<code>vapp vm list</code> and <code>vapp order set</code> where the commands are "
       "<code>vapp order</code> and <code>vapp order-set</code>. A filter that matches "
       "nothing and a command that runs look identical in a pipeline — exit 0, no "
       "output.<br><br>"
       "The paged read also caught a fixture lying: the demo's event collector returned "
       "the first page every time it was asked, which is indistinguishable from a real "
       "one until something reads twice. The snapshot suite noticed the events pane "
       "listing everything twice.<br><br>"
       "Search across environments answers live now, and an environment that will not "
       "answer falls back to its cached index rather than dropping out of the result "
       "silently — with the age on the row, because a photograph is worth having and "
       "worth knowing about.",
   tag="reported"),

 dict(n=247, area="Parity", title="The page knew nine things about a host and the command line knew four",
   symptom="<em>host info on the CLI doesn\'t show much compared to the TUI. They should "
           "show the same — the TUI is the source of truth for how much information "
           "should be displayed. And it should be possible to filter by section.</em> "
           "Followed by the standing rule: <em>when I ask for something in the TUI, it "
           "should be obvious to add it to the CLI with an unattended way to query it.</em>",
   cause="Two block builders per type, written independently. The page grew network "
         "topology, physical NICs, VMkernel ports and both storage sections; "
         "<code>host info</code> stopped at four. Measured across every type: the cluster "
         "was missing utilisation, the per-host table, its VMs, DRS and HA; the VM was "
         "missing utilisation, the VMware Tools block, its NICs and its OVF properties; "
         "the datastore, network and pool were each missing the list of what is in them.",
   fix="What is <em>selected</em> and what is <em>decoded</em> now live in two shared "
       "modules — <code>hostview</code> for the host\'s per-device lines and "
       "<code>pageview</code> for object selection, the VMware Tools block and the DRS "
       "and HA decoding — and both surfaces call them. Every <code>info</code> command "
       "takes <code>--section</code>, repeatable, with <code>--section ?</code> listing "
       "what there is, and <code>--json</code> now carries the sections as data.",
   why="The interesting part is what the two surfaces should share, and it is not "
       "layout. A pane that scrolls and a terminal that wraps do not want the same "
       "columns, so each still draws its own. What they must not each own is the "
       "<em>selection</em> — which VMs a network carries — and the <em>decoding</em> — "
       "what <code>guestToolsSupportedOld</code> means. Those are facts about vSphere, "
       "and two copies of a fact is how the surfaces come to disagree without anybody "
       "noticing.<br><br>"
       "A list goes in one flag or several — <code>-s \"hardware, physical-nics\"</code> "
       "and <code>-s hardware -s physical-nics</code> are the same request. The comma is "
       "what anybody types first, and refusing it teaches nothing: it just means retyping "
       "the line with more flags in it. It works on all seven commands that offer "
       "<code>--section</code> because there is one parser behind the flag, and the test "
       "walks the command tree rather than naming them — a type that grows an "
       "<code>info</code> tomorrow is covered without anybody remembering to add it. A "
       "section asked for <em>by name</em> also prints when it is empty, which sections "
       "nobody asked for do not: silence in answer to a direct question cannot be told "
       "apart from a command that did not run.<br><br>"
       "Sections are named for what they are rather than by position: "
       "<code>storage-adapters</code> and <code>storage-devices</code>, not "
       "<code>storage</code>, and a prefix matching both is refused rather than guessed. "
       "The label column now sizes itself, because <code>migration threshold</code> ran "
       "straight into its value at the fourteen cells that were right when every label "
       "was one word.<br><br>"
       "Two tests hold the rule rather than the instance: one compares the page against "
       "<code>info</code> for every type the demo fixture covers, and a live one does the "
       "same against a real vCenter — where it also checks that the VMs listed by both "
       "are the <em>same</em> VMs, since a section that exists and is empty would "
       "otherwise pass. A section added to a page tomorrow fails them until it reaches "
       "the command line.",
   tag="reported"),

 dict(n=246, area="Events", title="A third of the events pane spent repeating the message",
   symptom="<em>Make the events pane about 90% of the available space. There is a huge "
           "loss from long user names like vpxd-extension-xxxx — the message should take "
           "the most space. Remove the user column, the user is in the message anyway.</em>",
   cause="The account column was sized to the accounts actually present, which was the "
         "right fix for a different problem — a fixed 18 had been cutting "
         "<code>administrator@…</code> to nothing. But vCenter\'s own service accounts are "
         "named <code>vpxd-extension-3f2b1c9a-…</code>, and one of those in a set of forty "
         "events took a third of the pane away from every message in it, to repeat what "
         "vCenter has already written into the text it formats.",
   fix="No account column, and the pane takes 95% of the width and 90% of the height.",
   why="This is the one pane that overrides <code>.pane-modal</code>\'s 96-cell ceiling, "
       "and the override is the interesting part. That ceiling exists so a popup on an "
       "ultrawide terminal is not an ultrawide popup — right for a form or a chooser, "
       "whose content is fields. The events pane holds prose, and the reason to open it "
       "is usually the long line. So it is exempt, by name, in the guard that enforces the "
       "rule: an exception with a reason beside it, rather than a threshold quietly "
       "raised until nothing fails.<br><br>"
       "The filter still matches the account even though the column is gone — finding an "
       "event by who caused it is worth keeping, and the account is in the message text "
       "where the highlight lands. Two tests had been quietly relying on the column: one "
       "expected two highlights for a word appearing in both the account and the message, "
       "and the scroll test had a fixture that no longer overflows a pane this tall, so "
       "it now runs on a deliberately short terminal.",
   tag="reported"),

 dict(n=245, area="Storage", title="A word that named nothing, standing where the vSAN tag should have been",
   symptom="<em>Do not show a tag with \"partitioned\" — keep the other tags. On "
           "vcf910400 the hosts do not show the vSAN tags any more, which is wrong.</em>",
   cause="Two faults reading as one. The vSAN tags come from "
         "<code>vsanHostConfig.storageInfo.diskMapping</code>, and that host is vSAN "
         "<strong>ESA</strong>: there are no disk groups to map, so the field is empty on "
         "every ESA host in existence and those disks never had a tag from the config at "
         "all. What made it visible was the catch-all added with the unmounted check — "
         "with no claim to show, the row said <em>partitioned</em>, which names nothing, "
         "since every disk in the section has partitions.",
   fix="The catch-all is gone, and vSAN\'s own partition types — <code>0xfa</code> and "
       "<code>0xf9</code> — are recognised. An ESA host tags its disks from the partition "
       "table, which is the only thing on an ESA host that knows.",
   why="The OSA hosts are untouched and keep the finer answer: the disk-group config "
       "names the cache disk apart from the capacity disks, and the partition table "
       "cannot — so the config is still asked first, and the table only fills gaps. "
       "Checked on both: 20 <em>vsan</em> plus 4 <em>vsan cache</em> on the OSA host, and "
       "the ESA host\'s two storage-pool members now tagged where they read "
       "<em>partitioned</em> before.<br><br>"
       "The general lesson is the catch-all itself. It was added to avoid saying "
       "<em>none</em> about a disk that was not empty, which was right — but a fallback "
       "that fires whenever nothing else matched will sooner or later fire where the real "
       "answer was simply being looked for in the wrong field, and it hides that. What "
       "replaced it says only what the partition types actually say, and nothing when "
       "they say nothing.",
   tag="reported"),

 dict(n=244, area="Storage", title="A partition count, and the round trip it costs",
   symptom="<em>Show the partition count on each device in parentheses.</em>",
   cause="Nothing vCenter holds carries it — not the LUN, not the filesystem list, not "
         "any datastore. The only source is the host\'s own partition table, which this "
         "page had started reading one issue earlier, but deliberately only for the "
         "devices no mounted volume accounted for.",
   fix="The same call, now covering every device, and a <em>(5 partitions)</em> column "
       "after the tags. A disk with none carries no count — the <em>none</em> tag is "
       "already that answer, and \"(0 partitions)\" beside it is the same sentence twice.",
   why="Worth being straight about the cost, because it reverses a decision made two "
       "issues earlier for good reasons: asking about every device rather than the "
       "unexplained ones takes the 26-drive host\'s configuration read from 0.8 s to about "
       "1.6 s. It is one call rather than twenty-six, it is in the page\'s slow pass after "
       "the screen has drawn, and there is no cheaper source — a count that is only on "
       "some rows is not a column.<br><br>"
       "An unreadable partition table leaves the count <code>None</code> and the row blank "
       "rather than showing zero: one is unknown and the other is empty, and a section "
       "that draws them the same way is lying about one of them. It also must not invent "
       "a claim — a host that refuses the call keeps every tag that never needed it, and "
       "that has its own assertion.<br><br>"
       "The five column widths moved into one <code>lun_widths()</code> while this landed: "
       "four tests were each rebuilding that list by hand, which is three more chances to "
       "measure a column differently from the screen that draws it.",
   tag="reported"),

 dict(n=243, area="Storage", title="Naming ESXi\'s own partition after the filesystem nobody mounts",
   symptom="<em>Change vmfs-l to esx-osdata and use another colour, light orange — keep "
           "unmounted as dark orange.</em>",
   cause="<em>vmfs-l</em> is what VMware calls the filesystem; it is not what the row is "
         "being asked. A storage line answers <em>what is on this disk</em>, and the "
         "answer here is ESXi itself — the OSDATA volume holding the scratch area, the "
         "logs, the core dumps and the persistent config. Naming it after a filesystem "
         "flavour makes it look like a lesser <em>vmfs6</em>, which is exactly the "
         "confusion the tag was split out to avoid.",
   fix="<em>esx-osdata</em>, in a light orange added beside the existing one.",
   why="The two oranges are the point: <em>esx-osdata</em> and <em>unmounted</em> are "
       "both facts about a partition you did not put there, one harmless and one a "
       "warning, so they are a shade apart rather than a hue apart — related at a glance, "
       "and never mistaken for each other. It could not stay muted: muted is what "
       "<em>none</em> wears, and a disk carrying ESXi is not an empty disk.",
   tag="reported"),

 dict(n=242, area="Storage", title="A disk tagged free that had a datastore on it",
   symptom="<em>On one host, vmhba1 shows a disk with \"None\" which is "
           "incorrect — I see two disks there, both with a VMFS partition.</em>",
   cause="The tags come from the host\'s mounted-volume list, and that disk\'s volume is "
         "not mounted. Nor is it a datastore in this vCenter — no datastore object has it "
         "as an extent — so vCenter genuinely does not know it is there. Confirmed "
         "against the host\'s own partition table, which is the only thing that does: "
         "partition&nbsp;1, type <code>vmfs</code>. The other disk of the pair carries "
         "five partitions and reported correctly, which is what made the wrong one look "
         "like an ordinary spare.",
   fix="Devices that came back with no claim get one extra question — the host\'s "
       "partition table — and are tagged <em>vmfs</em>&nbsp;<em>unmounted</em>, "
       "<em>partitioned</em>, or left as <em>none</em> only when the table is empty.",
   why="This is the one storage tag that is a warning rather than a label, so it is the "
       "one in orange: <em>none</em> is what somebody reads immediately before "
       "reformatting a disk, and this one was a detached datastore. It does not say "
       "<em>vmfs6</em> — the partition table carries no version, and claiming one would "
       "put it beside the mounted datastores as though it were one of them.<br><br>"
       "Asked narrowly, because it is not cheap: 1.45&nbsp;s for all twenty-six devices "
       "on that host against 0.17&nbsp;s for the single device that had no answer, and no "
       "call at all on a host where everything is accounted for — which has its own test, "
       "since a fallback that quietly runs every time is a latency regression on every "
       "host page in the estate. ESXi\'s own slice types are not counted as partitions "
       "worth naming; a disk carrying only those reads <em>partitioned</em>, which is "
       "still not <em>free</em>.",
   tag="reported"),

 dict(n=241, area="Storage", title="Twenty-six devices in the order the array happened to name them",
   symptom="<em>Sort STORAGE DEVICES by vmhba, like STORAGE ADAPTERS.</em>",
   cause="vCenter returns the adapters numerically and the devices in whatever order the "
         "LUN list came back in — on the reported host: vmhba11, vmhba2, vmhba13, "
         "vmhba15, vmhba23. Two sections about the same twenty-six pieces of hardware, "
         "one of them findable. Nothing sorted either: the adapters only looked sorted "
         "because the server had sorted them.",
   fix="Both lists ordered by adapter in <code>gather</code>, with a natural key — "
       "<em>vmhba2</em> before <em>vmhba11</em> — and the device identifier breaking "
       "ties, since a section that reshuffles its own rows between two reads is worse "
       "than one that never sorted.",
   why="On the data rather than in the renderer, and the adapters sorted with the same "
       "key rather than trusting the order they arrived in: the point of the request is "
       "that the two sections <em>agree</em>, which is not something to leave to a "
       "server's whim. A device whose adapter is unknown sorts last — an empty string "
       "leads every alphabetical sort, which would have put the one row with no answer "
       "above the twenty-six that have one.<br><br>"
       "Tested live rather than against the fixture: the demo carries no host config, so "
       "the section this is about does not exist there. The test drives the real page and "
       "reads the order off the drawn lines, and it fails on that vCenter with the sort "
       "removed — the host really is unordered at source.",
   tag="reported"),

 dict(n=240, area="Storage", title="The same colour in two different shapes reads as two colours",
   symptom="<em>The device partition tags are not the same colour as the VMkernel vSAN "
           "tag — that one is black text on yellow, the partition tags are dark grey.</em>",
   cause="They shared a colour and not a shape. The VMkernel services are drawn with the "
         "hue as the <em>background</em> and the label knocked out of it; the storage "
         "claims went in as this app\'s quieter chip — the colour on the panel line — "
         "which reads as grey from a foot away whatever hue it is given. So the table "
         "that was added specifically to stop vSAN appearing in two yellows produced "
         "vSAN appearing in two shapes instead.",
   fix="<code>solid_chip()</code> beside <code>chip()</code> in the widgets, and both "
       "renderers call it.",
   why="The shape carries as much as the hue, and a rule that only covers the hue is half "
       "a rule. Worth noting how it happened: two renderers each wrote their own "
       "<code>f\"… on …\"</code> string, which is the same drift the colour table was "
       "meant to prevent one level up. The test now forbids a hand-drawn chip in either "
       "renderer as well as asserting the two styles are identical.",
   tag="reported"),

 dict(n=239, area="Storage", title="A version printed in the same grey as the word beside it",
   symptom="<em>Can you make the firmware and driver versions use a bit more coloured "
           "values, and not dark grey.</em>",
   cause="Grey is this page\'s colour for the things it prints so you do not have to ask: "
         "labels, units, the word <code>fw</code>. The versions had been given it too, "
         "which put a NIC\'s firmware revision in the same ink as the three letters "
         "announcing it — so the row read as one long caption, and the one field on it a "
         "vendor advisory is written against was the hardest thing on the line to find.",
   fix="A <code>VERSION</code> hue named beside the other palette entries, on the driver "
       "version and firmware of every physical NIC and the firmware of every storage "
       "device. The labels stay muted, so the value is what carries.",
   why="Violet because every other categorical colour already on those rows means "
       "something: amber is vSAN, blue is a datastore, cyan is a protocol, and the MAC "
       "has its own. The driver <em>name</em> stays grey deliberately — on a matched set "
       "of adapters it is the same string on every row, and colouring it would light up "
       "the column that carries no information while the one that does sits beside it. "
       "Named once in the theme, like the tag colours a request earlier: a hex typed into "
       "a renderer is how a page ends up with two slightly different violets and nobody "
       "able to say which is right, and the test asserts the renderers do not contain "
       "one.",
   tag="reported"),

 dict(n=238, area="Storage", title="Twenty-six identical drives and no way to tell which were in use",
   symptom="Asked for a tag on a host\'s storage devices saying which hold a vSAN or VMFS "
           "partition — then, on seeing it, for the chip styling the VMkernel tags use "
           "rather than literal brackets, and for the unclaimed devices to be marked too.",
   cause="Neither answer is on the device. A LUN does not record what claimed it: the "
         "filesystem list names the device each volume extends onto, and the vSAN config "
         "names the cache and capacity disks of every disk group. So a section listing "
         "twenty-six identical NVMe rows differed only in a hex string, and the first "
         "question anybody asks of it — which of these are in use, and by what — was not "
         "answered at all.",
   fix="A tag column between the locality and the identifier: <em>vsan</em>, "
       "<em>vsan cache</em>, <em>vmfs6</em>, or <em>none</em>. Both sources are "
       "already on the host config this page fetches, so it costs no round trip.",
   why="<em>vsan cache</em> is named apart from <em>vsan</em> because in a disk group "
       "they are two different jobs and losing the cache loses the group. And a VMFS-L "
       "volume — ESXi\'s own system partition, named <code>OSDATA-…</code> — is a "
       "<code>VmfsVolume</code> that reports its type as <code>OTHER</code>: calling it "
       "<em>vmfs6</em> beside a real datastore would send somebody looking for a "
       "datastore that is not there. (It read <em>vmfs-l</em> at first; see issue&nbsp;243.)<br><br>"
       "Marking the empty ones matters more than it sounds. On a host of identical drives "
       "the question being asked is usually <em>which are free</em>, and a blank column "
       "is not an answer to it. It reads <em>none</em> rather than <em>no partitions</em>: "
       "in a column of <em>vsan</em> and <em>vmfs6</em> it can only mean one thing, and a "
       "column sized to a sentence pushes every identifier to the right.<br><br>"
       "The colours are a table beside <code>SERVICE_COLOURS</code> rather than a "
       "dictionary in the renderer, which is the point of the request that produced them: "
       "vSAN is the same amber the VMkernel vSAN tag wears, because one subsystem in two "
       "yellows on one page is worse than no colour at all. VMFS takes the datastore blue "
       "— a VMFS partition <em>is</em> a datastore — and VMFS-L pointedly does not, being "
       "ESXi\'s own partition. A claim nobody has taught it gets a stable hue from its own "
       "name, the same way an unknown VMkernel service does.",
   tag="reported"),

 dict(n=237, area="Keys", title="The global shortcuts were global only where nothing else wanted them",
   symptom="<em>Ctrl+E and Ctrl+T should be global and work everywhere.</em>",
   cause="They are bound on the app, which sounds global and is not: an app binding is "
         "reached only when nothing above it wanted the key. Every modal swallowed them — "
         "the actions pane, the help overlay, the deploy form — and the Search view\'s "
         "filter box took <kbd>Ctrl+E</kbd> for itself, since an <code>Input</code> takes "
         "almost every key. Which is exactly the set of screens somebody reaches for the "
         "environment manager <em>from</em>.",
   fix="<code>priority=True</code> on the three keys advertised as working everywhere — "
       "<kbd>Ctrl+E</kbd>, <kbd>Ctrl+T</kbd> and <kbd>Ctrl+K</kbd>, which had the same "
       "fault and was not reported yet.",
   why="Three keys documented as global should not be global in different amounts, and "
       "the one nobody had complained about was going to be the next report. The test "
       "presses all three from five screens, two of which hold a text field, because "
       "that is where the failure actually lived.",
   tag="reported"),

 dict(n=236, area="Explorer", title="A VM being cloned was in the inventory and not in the tree",
   symptom="<em>I still don\'t see a cloning VM in the explorer view, it should show with "
           "a spinner.</em>",
   cause="Three faults stacked, and the first two are why it was invisible rather than "
         "merely unmarked. Measured against a real clone on the lab vCenter: the "
         "destination is registered 2.4 s in, at 40% — but with no host yet. The Hosts "
         "lens places a VM under its cluster <em>via its host</em>, so it fell through to "
         "its folder, which that lens does not draw, and the row was dropped. And the "
         "pushed change arrives at +0.2 s — before the VM is registered — with the next "
         "one only at +50 s, when the copy finishes, so the tree read too early and had "
         "no reason to look again.",
   fix="A folder the lens does not draw is hidden rather than skipped, so anything under "
       "it is carried up to something that is; the Hosts lens draws VMs under a "
       "datacenter, which is where an unplaced one lands. While any task is running the "
       "tree re-reads every five seconds and stops the moment none is. And the row is "
       "marked with a spinner and the word <em>creating</em>.",
   why="vCenter offers no way to tie a destination to the task making it: the clone task "
       "belongs to the <em>source</em>, and the destination carries none — checked, its "
       "<code>recentTask</code> is empty throughout. What it does lack is its instance "
       "uuid, which is assigned when the copy completes. That plus the missing host is "
       "the mark, and both are needed: an unset property is <em>absent</em> from a "
       "collected row rather than None, so \"no uuid\" cannot be told from \"never "
       "asked\".<br><br>"
       "The obvious implementation was worse. Keying busy objects by "
       "<code>info.entity</code> meant asking the collector for it — which is exactly "
       "what an existing test forbids, because a task whose entity is a type pyVmomi "
       "cannot map, a content library sync on a provider vCenter, fails to deserialise "
       "and takes the row with it. Matching on the name vCenter already reports is worse "
       "in theory and correct in practice.<br><br>"
       "One more collision on the way — <code>self._nodes</code>, which is Textual\'s own "
       "child list. The guard now reads every method rather than constructors alone, "
       "which is how this one was missed.<br><br>"
       "Two follow-ups from watching it work. It was drawn beside the datacenter, which "
       "was where an unplaceable row was carried to — but a clone knows its <em>pool</em> "
       "from the first second, and the pool knows its cluster, so it is drawn in the "
       "cluster it is being made in and does not jump when the copy finishes. And its "
       "spinner was frozen while the template\'s turned: the template is the clone\'s "
       "source and has a task, so the timer repainted it, while the copy — which has no "
       "task naming it, the whole difficulty — was never in the set the timer walked.",
   tag="reported"),

 dict(n=235, area="Deploy", title="The deploy form counted an answer that is not one",
   symptom="<em>The information text for placement is wrong — it says 2 to choose from "
           "for datastores and counts &quot;unspecified&quot;. Same for network and "
           "folder. Also, can the defaults be the template\'s own settings?</em>",
   cause="The count was <code>len(options)</code>, and the first option in an optional "
         "field is the blank that means <em>leave it where the source is</em>. So a "
         "vCenter with one datastore offered <em>2 to choose from</em> — a number an "
         "operator checks against their estate and does not find. And the form opened "
         "with a dash in compute and datastore, which are the two answers the source "
         "already has.",
   fix="The blank is not counted. The form opens on the template\'s own host and its own "
       "datastore, its own folder and, per NIC, its own network.",
   why="The host rather than the cluster, because a template is registered on one and the "
       "placement rules narrow the datastores and portgroups to what that host can "
       "actually reach — the same narrowing the clone itself is subject to. All of these "
       "remain legitimate as blanks; the point is that a form showing a dash for every "
       "one makes an operator answer questions vCenter would have answered identically, "
       "and gives them nothing to compare a deliberate change against.",
   tag="reported"),

 dict(n=233, area="Explorer", title="The tree collapsed itself every time the vCenter changed",
   symptom="<em>When cloning a VM I don\'t see it in the tree view — I thought we fixed "
           "the explorer to refresh automatically with WaitForUpdatesEx.</em>",
   cause="The watcher was working. Measured it: creating a VM on the vCenter produced "
         "<code>Change(tags={\'vm\', \'tpl\'}, structural=True)</code> within a second, "
         "and the tree did rebuild and did contain the new VM. What it also did was "
         "reset every branch to the defaults and the cursor to row zero — so the object "
         "that caused the rebuild was inside a branch that had just snapped shut, in a "
         "tree that had jumped back to the top.",
   fix="What the operator opened and closed is remembered by moref and beats the "
       "defaults in both directions, the roots included; the cursor goes back to the "
       "object it was on. Nothing else about the refresh changed, because nothing else "
       "was wrong with it.",
   why="Two traps on the way, both worth keeping. The state was first held in "
       "<code>self._open</code> and <code>self._closed</code> — and "
       "<code>MessagePump</code> owns <code>_closed</code>, so the framework replaced the "
       "set with a bool the moment the screen closed and the failure read "
       "<em>argument of type &#39;bool&#39; is not iterable</em> from a line that "
       "mentions no bool. The guard that exists for exactly this missed it twice over: it "
       "skipped names beginning with an underscore, and it read only plain assignments "
       "where this was an annotated one. Both fixed — and it immediately found a second "
       "collision nobody had noticed, <code>TaskScreen._closing</code> against "
       "<code>MessagePump._closing</code>.<br><br>"
       "And the first cursor test passed with the restore deleted, because the rebuilt "
       "tree had the same shape and the same line number landed on the same object. It "
       "asserts the cursor left the first row before it asserts where it came back to.",
   tag="reported"),

 dict(n=234, area="Guest", title="Only some of a VM\'s addresses reached the screen",
   symptom="Asked for every IP address VMware Tools reports, in the VM page\'s Tools "
           "section.",
   cause="The page read <code>ipConfig</code> and nothing else. That is what a modern "
         "open-vm-tools fills in — with the prefix length — but a guest that reports only "
         "the flat <code>ipAddress</code> list had nothing on screen at all, and neither "
         "did an address vCenter had picked as primary that no NIC claimed.",
   fix="Both sources, the flat list as a per-NIC fallback so nothing is listed twice, and "
       "the primary appended only when no NIC claimed it.",
   why="Each address says which interface it is on, because on a VM with two legs that is "
       "what makes them actionable: which one to ssh to, which one the firewall sees. And "
       "the fallback is per NIC rather than a second pass over everything, so a guest that "
       "fills in both — most of them — does not list every address twice.<br><br>"
       "Reported again the next day against a VM called <em>ploup</em>, and this time the "
       "page was right: that guest reports no interfaces at all — no addresses, no routes, "
       "DNS pointing at 127.0.0.1 — with a connected adapter and Tools running. Being "
       "right and unable to say so is indistinguishable from being broken, which is how "
       "it came back as a bug. Three situations look identical as a blank line and are "
       "not the same problem: nobody to ask (Tools is not running), nobody listening "
       "(every adapter disconnected, or none fitted), and nothing to say — a guest whose "
       "networking did not come up, which is worth seeing on the page rather than "
       "discovering later.",
   tag="reported"),

 dict(n=232, area="Deploy", title="Deploy from a template asked for a name and nothing else",
   symptom="<em>Selecting a template, x then D, only asks for the VM name, everything "
           "else is missing, and validating fails with `deploy from this failed: "
           "VirtualMachine.clone parameter invalid`.</em>",
   cause="The entry ran a clone straight from the actions pane with a one-line prompt for "
         "the name, filling the rest in from the template's own parent and pool. A clone "
         "needs a folder, a resource pool, a datastore, its NIC map and its OVF answers, "
         "and leaving vCenter to refuse the rest produces a fault nobody can act on.",
   fix="<kbd>D</kbd> opens the same form the Template Manager uses — name, placement, "
       "networks, properties — and the work runs through the same "
       "<code>DeployRunner</code>. The mixin existed for exactly this; the detail page "
       "just had to say where its result goes.",
   why="Testing it turned up why nobody had noticed in the suite: the demo inventory "
       "built its template rows with <code>tag: \"vm\"</code>. Every screen keys off "
       "the tag, so a template in the fixture was showing a <em>VM's</em> actions — "
       "power on, console, vMotion — and the deploy entry could not be reached at all. "
       "Live rows say <code>tpl</code>. Fixing the fixture also corrected the tree icon, "
       "which had been drawing templates as VMs in two screenshots nobody read closely."
       "<br><br>"
       "Then, on the form itself: <em>it was missing the footer shortcut bar</em> — and "
       "<kbd>^S</kbd> is the only way to submit it, so losing the footer loses the deploy. "
       "The pane was auto-height with an auto-height body and declared its own border, "
       "background and padding rather than taking the skeleton's; a template with a dozen "
       "OVF properties grew the body until the shortcut bar was pushed past the bottom. "
       "Fixed height, <code>1fr</code> body, exactly as every other tall pane here does. "
       "The shared skeleton test passed throughout, because the demo's template declares "
       "two properties and the form was never long enough to overflow — so the test that "
       "matters drives a template with eighteen, at three terminal heights.<br><br>"
       "Verified by deploying: <code>zcli-vsphere-test-deploy1</code> cloned from "
       "zbox-13.6 through <kbd>x</kbd> <kbd>D</kbd> <kbd>^S</kbd>, checked on the vCenter, "
       "and destroyed.",
   tag="reported"),

 dict(n=231, area="Layout", title="Two kinds of scrollbar, because the thin one was declared per widget",
   symptom="<em>I thought I suggested a style fix to make the scrollbar thinner — I do see "
           "a scrollbar with a much larger width, and this should be consistent.</em>",
   cause="<code>scrollbar-size: 1 1</code> was there, nine times: once on "
         "<code>DataTable</code>, once on <code>Tree</code>, and once on each pane body "
         "that happened to scroll. The global rule beside them set only the colours. So "
         "every pane written after that list got Textual's two-cell default, and the "
         "app had both kinds in it.",
   fix="One declaration, on <code>*</code>, beside the colours that were already there. "
       "The nine copies are gone.",
   why="The same shape as the pane bars a few entries up: a rule that has to be "
       "remembered per widget is a rule that will be forgotten by the next widget. The "
       "test walks ten panes and reads what each widget <em>computes</em> rather than "
       "what the stylesheet says, and also asserts the declaration appears once — the "
       "second half is what stops it being re-added per pane later.",
   tag="reported"),

 dict(n=230, area="Navigation", title="A cluster led to its hosts and not to their storage",
   symptom="<em>In a cluster view, `g` related doesn't show datastores connected or "
           "network portgroups?</em> It listed VMs, hosts, templates, a resource pool and "
           "a folder — and no storage, no networks.",
   cause="<code>related</code> reads reference properties off the row it is handed, and "
         "the cluster row was collected without <code>datastore</code> and "
         "<code>network</code>. Nothing to read, so nothing found. A datacenter reached "
         "both — through its root folders — which is why this looked like a rule rather "
         "than a gap.",
   fix="Two properties added to what a cluster collects. Nothing else changed: the "
       "forward-reference table already knew that <code>datastore</code> means datastores "
       "and <code>network</code> means portgroups.",
   why="They are the two questions a cluster page is usually opened to answer — what "
       "storage do these hosts share, and what can these VMs be attached to. On the "
       "production cluster it went from five groups to seven: 12 datastores and 39 "
       "networks that were reachable from every host in it and from the cluster itself "
       "not at all.<br><br>"
       "The captured fixtures predate the property, so a test written against them would "
       "have failed for a fixture's reason rather than the code's. The hand-built demo "
       "inventory carries it now, which is where a relationship belongs anyway — and the "
       "test also asserts the property is collected, since a demo agreeing with itself "
       "proves nothing about a live vCenter.",
   tag="reported"),

 dict(n=229, area="Actions", title="A host in maintenance was offered maintenance mode",
   symptom="<em>A host in maintenance mode should not offer the capability to enter "
           "maintenance mode again — show only actions that can be done from the current "
           "state, and the same for VMs.</em> And the tree drew that host with a green "
           "power circle <em>and</em> an orange half circle.",
   cause="The availability rule knew two states, <code>poweredOn</code> and "
         "<code>poweredOff</code>, so anything that turned on something else — a host's "
         "maintenance flag — had no way to say so and was offered always. And the tree "
         "appended the maintenance mark to the power glyph rather than instead of it.",
   fix="A state can now be a set, and the two that are not power states — "
       "<code>inMaintenance</code>, <code>notInMaintenance</code> — are predicates beside "
       "the rule rather than inside it. Entering maintenance is greyed on a host already "
       "in it, leaving it is greyed on one that is not, and each says which rather than "
       "only going grey. In the tree a host in maintenance carries one mark and the words "
       "<em>(Maintenance Mode)</em>.",
   why="Widening the rule found a second fault of the same kind, in the other direction: "
       "<em>power on</em> required <code>poweredOff</code>, so a <em>suspended</em> VM "
       "could not be resumed from the pane — and resuming is the same "
       "<code>PowerOnVM_Task</code> a powered-off VM gets. Both it and power off take "
       "<code>suspended</code> now. An action offered from a state it cannot run in "
       "fails when pressed; one hidden from a state it <em>can</em> run in is worse, "
       "because nothing on the screen says why.<br><br>"
       "A row that cannot answer — collected without the property — greys nothing out. "
       "Hiding an action because the caller did not ask for a field would be the pane "
       "blaming the operator for someone else's query.<br><br>"
       "Then, reported from the explorer's preview: <code>st  mnt</code> and "
       "<code>ver  8.0.3</code>, which are neither words nor values. A four-cell heading "
       "is right above a four-cell column and wrong as a label, so a column can carry a "
       "long name and a long value for the places that show one per line — "
       "<em>state · Maintenance Mode</em>, <em>version · 8.0.3 build 24022515 (ESXi 8.0 "
       "Update 3c)</em> — falling back to the table forms everywhere the short one is "
       "already a word. Then trimmed again on being read: <em>just show the codename</em>. "
       "The version, the build and the name are one fact said three times, and nobody "
       "discusses a host by its build number — it reads <em>ESXi 8.0 Update 3c</em>, and "
       "falls back to the version and build only where the feed cannot name the build at "
       "all.<br><br>"
       "And then: <em>it is greyed out, but I can still select and enable it.</em> Greying "
       "was only half of it — the row still ran when <kbd>Enter</kbd> was pressed on it, "
       "which is worse than not greying at all, because the pane says one thing and does "
       "another. Every way in obeys the rule now: the cursor, the accelerator letter and "
       "a double click. The refusal is silent, since the reason is already on the row it "
       "was pressed on, and the key is still swallowed so a greyed <kbd>m</kbd> does not "
       "fall through to whatever else might be listening.",
   tag="reported"),

 dict(n=228, area="Lifecycle", title="The release history was a toggle inside a page about something else",
   symptom="Asked for the release-notes URLs the virten feeds carry, and for the "
           "<kbd>space</kbd> expansion to become a pane of its own — reached from the "
           "actions list on a vCenter or a host, showing the current release and every "
           "newer one, the full JSON for whichever is selected, and a way to yank the "
           "notes URL or open it.",
   cause="The detail page answered one question — is there something newer — and then "
         "grew a second subject underneath it. And the parser read the six fields it "
         "reasons about and dropped the rest, so a field virten added needed a release of "
         "this tool to become visible.",
   fix="A pane on <kbd>x</kbd> <kbd>u</kbd>: the running build marked, every release on "
       "its line newest first, and every field the feed carried for the selected one, "
       "verbatim. <kbd>o</kbd> opens the notes, <kbd>^Y</kbd> copies them, <kbd>r</kbd> "
       "fetches the feed — which the pane also does by itself when nothing is cached, "
       "because opening it is the request. The page keeps its one line and points at the "
       "pane; the <kbd>U</kbd> key and the <kbd>space</kbd> toggle are gone.",
   why="The premise was half right, and the half matters. vCenter publishes "
       "<code>releaseNotes</code> on all 218 of its releases; ESXi publishes it on none "
       "of its 393 — checked against the live feed, not assumed. So ESXi falls back to "
       "the build-number history virten publishes, <em>labelled as that</em>, because "
       "offering it as per-release notes would be the tool lying about its own source. "
       "What ESXi carries instead is better anyway: the image profile and the patch "
       "identifier are strings you paste into <code>esxcli</code> and a baseline rather "
       "than a page you read — and the whole <code>esxcli software profile update</code> "
       "command is on the copy list, since wrapping the profile in the invocation and "
       "pointing it at the depot is the part everybody looks up.<br><br>"
       "Two things fell out of building it. The running build is in the list rather than "
       "just the newer ones: <em>am I four behind</em> and <em>what am I on</em> are "
       "asked in the same breath. And a build the feed does not carry — an OEM image, or "
       "one older than the feed keeps — gets a row saying so, rather than a list with no "
       "<kbd>●</kbd> in it and no explanation. The fixture host is exactly that case, "
       "which is how it was found.<br><br>"
       "Then: <em>the current link does not work</em>. Two faults behind one report. The "
       "ESXi fallback URL had been written from memory and 404'd — a link nobody had "
       "fetched — and no attempt was made to reach Broadcom at all, on the strength of "
       "the feed not carrying one. It does not, but the pages exist, and their addresses "
       "follow the pattern the vCenter feed's own links publish: 7.0 and 8.0 under the "
       "vSphere docs keyed by update letter, 9.0 moved into the VCF documentation keyed "
       "by full version. Eleven of fourteen sampled release names resolve; a "
       "security-only build maps to its update's page because VMware documents the pair "
       "together, and the ones with no known page fall back rather than inventing an "
       "address. The pane says which of the three the link is, since two of them are this "
       "tool's work rather than the feed's.<br><br>"
       "The lesson is the test, not the pattern: a URL that parses, renders and 404s is "
       "invisible to every mocked feed in the suite. There is a live test now that "
       "fetches the newest three of each product and fails on anything that is not a 200 "
       "— no vCenter fixture, because it goes to Broadcom and virten and nowhere else."
       "<br><br>"
       "Two smaller things on the same pane: the key now says <em>open release notes</em> "
       "rather than <em>open notes</em>, and the build number was being drawn in "
       "<code>theme.LINE</code> — the colour of a rule, not of text — as were the field "
       "names beside it. The build number is what you match against "
       "<code>vm info</code> and against vCenter itself, so it is read on every row "
       "rather than glanced past.<br><br>"
       "The test for that passed against the dark version first: it matched the build "
       "number by text, and the field block below the list has a field <em>called</em> "
       "<code>build</code> whose value is the same number in a different colour. It looks "
       "at the list rows only now.<br><br>"
       "And the pane stopped being a history. It listed a product's whole line — "
       "thirty-six releases for an 8.0 host — where nothing below the running build is a "
       "decision anybody is making: it shows what is newer, with the running build as the "
       "last row because that is the boundary the rest are measured from. On something "
       "fully patched that is the only row, and the pane says <em>nothing newer on this "
       "line</em> rather than leaving what looks like a list that failed to load. The "
       "entry reads <em>Available Updates · release notes</em>, and opening them is "
       "<kbd>Enter</kbd> rather than a letter — it is the only thing the pane does, so it "
       "gets the key that means <em>do the thing</em> everywhere else.<br><br>"
       "Trimming it exposed something worse than a long list. <em>Why is ESXi 8.0 U2e "
       "listed, that is an older release?</em> — and it was, with a build number "
       "<em>higher</em> than the running 8.0 U3c. Build numbers rise with time, not with "
       "version: a patch to an older update train ships after a newer one all the time, "
       "and 8.0 U2e (24789317) is newer in time and older in version than 8.0 U3c "
       "(24414501). Ordering by build alone offered a downgrade and called it an update — "
       "in the pane, in the <em>21 behind</em> count on the host page, and anywhere else "
       "<code>newer()</code> was asked. The feed had said so all along: "
       "<code>releaseLevel</code> reads <em>VMware ESXi 8.0.0 Update 3</em> on one and "
       "<em>Update 2</em> on the other, and both products spell the train in the third "
       "component of a version. Ordering is by train first and build second now; that "
       "host is 16 behind rather than 21, and the five that went were never upgrades.<br>"
       "<br>"
       "And the notes URL — 140 characters — ran past the pane and took the alignment of "
       "every field above it with it. Cut from the middle, keeping the site and the page "
       "name, since <kbd>⏎</kbd> opens it and <kbd>^Y</kbd> copies it whole.<br><br>"
       "Which came back as <em>this is a bit too short</em>: "
       "<code>https://techdoc…tes.html</code> says neither whose documentation it is nor "
       "which release. Two faults again. The cut kept a fixed two thirds from the front "
       "rather than protecting the part that identifies the link — it keeps the host "
       "whole now, dropping the scheme first when space is tight, because every one of "
       "these is https and that buys eight characters of the part that means something. "
       "And the pane was measuring itself before it had been laid out: the first paint "
       "sees a width of zero, the cut falls back to its floor, and that frame is the one "
       "that stays on screen until something else moves. It paints again once laid out — "
       "without which the better truncation changes nothing anybody sees.",
   tag="reported"),

 dict(n=227, area="Tasks", title="The spinner beside a running task never turned",
   symptom="<em>The very left column has an icon that is not animated when there is a "
           "progress bar — it's the famous Spinner() I've wanted since the beginning.</em>",
   cause="<code>theme.SPINNER = \"⠿\"</code>: a fixed braille glyph, which is a picture "
         "of a spinner rather than one. Rich has had <code>rich.spinner.Spinner</code> "
         "the whole time, and this app already wrapped it as a widget for its loading "
         "screen — a table cell is simply somewhere a widget cannot go.",
   fix="One shared <code>Spinner</code> for the app, exposed as a frame for the places "
       "that need a <code>Text</code> rather than a widget. The tasks pane turns it on "
       "the running rows at twelve frames a second, and the template catalogue turns it "
       "on <em>planning</em> — the one transfer state with no bytes to measure and so the "
       "one that most needs to look alive. The dead glyph is gone, with a test that "
       "nothing draws it again.",
   why="Rich picks the frame from the clock, so the helper holds no state and the caller "
       "only repaints on a timer. The tasks pane updates the one cell per running row "
       "rather than repainting the table: it rebuilds its rows from scratch, so twelve "
       "repaints a second would throw the cursor away twelve times a second.<br><br>"
       "Two test problems, both worth keeping. A spinner in a snapshot is a different "
       "picture every run, so the frame is frozen for that one screenshot — the only "
       "honest way to photograph something whose whole point is that it moves. And the "
       "first version of the behaviour test called <code>_spin</code> itself, so it "
       "passed with the timer deleted: it asserts something is <em>scheduled</em> to turn "
       "it, at an interval fast enough not to read as a stutter.<br><br>"
       "The last column was headed <code>TOOK</code>, which describes half of what it "
       "holds: running time on a task still going, total time on one that has finished. "
       "It is <code>DURATION</code> now, and the saved setting is carried across rather "
       "than dropped — a column somebody chose disappearing because the code renamed its "
       "key is the sort of thing that gets blamed on the vCenter.",
   tag="reported"),

 dict(n=226, area="Migration", title="Cross-vCenter vMotion shipped; ordinary vMotion never had a pane",
   symptom="<em>This may sound stupid, but we implemented xvMotion and not the regular "
           "vMotion.</em> Pressing <kbd>x</kbd> on a VM offered a migration to another "
           "vCenter and nothing for the move an operator makes weekly.",
   cause="Not an oversight in the engine — <code>vm move --host</code> has always done "
         "it — but the hard case got a five-phase wizard and the easy one got a flag. "
         "The TUI never asked "
         "<em>which host</em>, which is the only question a same-vCenter move has.",
   fix="<kbd>V</kbd> in the actions pane: every host in the vCenter, the VM's own cluster "
       "first with its own hosts, every other cluster underneath. One decision, so one "
       "pane rather than a wizard. <code>vm move --check</code> prints the same list.",
   why="The ordering <em>is</em> the feature. A move inside the cluster shares the VM's "
       "storage and its networks, DRS already balances across those hosts, and it is the "
       "cheap one; the rest are shown because sometimes they are the answer, and second "
       "because usually they are not. Both tests for that were written with the VM in the "
       "alphabetically-first cluster, so sorting by name passed them — they now put it in "
       "the cluster that sorts last, and a plain sort fails.<br><br>"
       "<code>CheckMigrate_Task</code> runs per candidate before the list settles, so a "
       "host that cannot take the VM carries vCenter's own sentence and <kbd>Enter</kbd> "
       "on it is refused rather than starting a task that fails with the same sentence "
       "four minutes later.<br><br>"
       "The key cost an argument with the suite. <kbd>V</kbd> pairs with <kbd>X</kbd> — "
       "vMotion here, cross-vCenter vMotion out of here — but the explorer binds "
       "<kbd>V</kbd> for the VMs lens, and a guard exists precisely to catch an operation "
       "landing on a letter another screen already uses. It is allowed, recorded in that "
       "guard with its reasoning: <kbd>V</kbd> opens a chooser and runs nothing, so "
       "reaching it by reflex costs a pane you press escape on.<br><br>"
       "A bar followed, asked for once the rest was right. vCenter reports real progress "
       "for a migration, so the pane drives one off the task rather than off a timer — a "
       "bar drawn from a clock looks the same whether the task is moving or wedged, which "
       "is the question it exists to answer. It stays on screen at 100% with the sentence "
       "underneath: a pane that vanishes when it finishes takes the only evidence it "
       "worked with it. Watched live at 5%, 20%, 27% … 97% on a real move.<br><br>"
       "Then two things the list was missing. Each candidate carries a CPU and a memory "
       "bar, through the same two functions the host list uses so a host reading 70% "
       "there reads 70% here: choosing a destination is choosing where the load goes, and "
       "a name and a VM count do not say that — three VMs on a host at 91% memory is a "
       "worse destination than twenty on one at 34%. And the bar names both ends, "
       "<em>esxi11 → esxi12</em>, because two hosts in an estate often differ by one "
       "character and naming only the destination leaves the more important half to "
       "memory. The finished line keeps it: the source is captured before the move, since "
       "afterwards the VM's current host <em>is</em> the target and it would read "
       "\"from esx-a2 to esx-a2\".<br><br>"
       "Then active memory beside consumed, which is the pair that actually decides "
       "whether a host can take another VM: consumed says how much the host has handed "
       "out, active says how much the guests are touching, and they diverge widely — "
       "70% consumed against 9% active on a real host here. It is a performance counter "
       "rather than a property, so it costs a <code>QueryPerf</code>; one, for every "
       "candidate at once, and a vCenter that will not answer for counters leaves the bar "
       "at zero instead of costing the operator the host list.<br><br>"
       "Three bars, a hostname and a verdict do not fit in 78 columns, so the pane is 116 "
       "— and the verdict stopped being a sentence. vCenter writes a paragraph, a row had "
       "seventeen columns left for it, and <em>The host does no…</em> is worse than "
       "useless: the row says <code>✗ rejected</code> and the line under the list carries "
       "the sentence in full for whatever the cursor is on. The row for the host the VM "
       "is already on says nothing at all now — an arrow and the VM's own icon, because "
       "it was the only three-word column carrying a sentence, on the one row nobody is "
       "choosing.<br><br>"
       "Two more from using it. <kbd>Enter</kbd> on the host the VM is already on raised a "
       "toast in the corner; there is nothing to do and nothing to say, since that row "
       "carries the arrow — it is a no-op, as it is for a host in maintenance or one "
       "vCenter rejected, where the reason is already on the row and under the list. And "
       "the pane locked itself after a successful move: a second migration is exactly as "
       "likely as the first with the list already open, so it re-checks instead — every "
       "verdict was about the old placement, and the host it just left had never been "
       "checked at all.<br><br>"
       "The test for the toast passed without proving anything: "
       "<code>app.query(\"Toast\")</code> is zero whether one was raised or not, because "
       "toasts render on a layer the app's query does not reach. It counts the app's own "
       "notification list now, and fails when the notification is put back.<br><br>"
       "Last on the bar: the two hostnames sat beside it. Two fully-qualified names and "
       "an arrow is sixty characters before the bar has started, and sharing a line left "
       "neither enough room — the names go above and the bar takes the width, which is "
       "what makes it readable from across the room, with a blank line between them and "
       "a sentence rather than a fragment: <em>Migrating xvtest-01 from esxi11 → esxi12 "
       "…</em>. Testing that needed a fake task that "
       "runs for a dozen polls and then finishes: one that never finishes is polled on a "
       "worker thread the pilot waits for on the way out, so \"never\" means the suite "
       "hangs rather than fails.",
   tag="reported"),

 dict(n=225, area="Inventory", title="The inspector was a stack of lists where the object is a tree",
   symptom="Tried it and reported five things: the moref belongs in the title; the cursor "
           "walked off the bottom with no scrolling; <kbd>→</kbd> should open a row the "
           "way <kbd>Enter</kbd> does; a <code>parent</code> or a child should be "
           "openable; and — the one that reframed the rest — <em>maybe this list view "
           "could be a tree, as this is basically a tree for the root object</em>.",
   cause="It pushed a new list per level. That answers <em>what is inside this</em> and "
         "loses <em>what is beside it</em>, which is most of what you are doing when you "
         "explore an object graph.",
   fix="One tree, with two ways in. <kbd>→</kbd> expands a row in place, keeping its "
       "neighbours in view; <kbd>Enter</kbd> re-roots the tree on the selection, so that "
       "subtree starts at the left margin — asked for a day later, because a whole VM "
       "opened at once is more than a terminal holds and a branch four levels down "
       "indents itself off the side. <kbd>←</kbd> collapses, steps out to the row above, "
       "then walks back up the roots you came through, landing on the row each was "
       "entered from. The view scrolls to keep the cursor on screen. The title "
       "carries the moref and the selected property path. Opening a managed object runs a "
       "fresh batched read for it and grafts the result in, so a VM leads to its folder "
       "and its folder to its datacenter without leaving the pane. <kbd>M</kbd> shows the "
       "methods of whatever is under the cursor.",
   why="Everything in memory opens for nothing — the object came back in one read — so "
       "only a managed object costs a round trip, and it costs exactly one.<br><br>"
       "Walking to a real folder found a fault worth keeping: pyVmomi declares "
       "<code>externallyManagedFolderInfo</code> on a Folder and vCenter 8.0.3 rejects "
       "the entire request for it, naming it in the fault. The first version fell back to "
       "reading properties one at a time — twenty round trips to show one folder. It now "
       "drops the named property and asks again, so a folder is one read plus a retry, "
       "and the property is reported as unsupported rather than silently absent.<br><br>"
       "One subtlety in the re-rooting: a managed object cannot be opened until it has "
       "been read, and the read is a thread. The <em>intent</em> has to survive it — "
       "pressing <kbd>Enter</kbd> on a <code>parent</code> and getting an expansion "
       "instead is the kind of near-miss nobody reports and everybody notices — so the "
       "pane remembers which of the two was asked for while the read is in flight."
       "<br><br>"
       "Two more came back from using it. The inspector would not open on the top node of "
       "the tree, because vSphere has no managed object for \"the vCenter\" and its row "
       "carries none — but the API has a root, and <code>ServiceInstance.content</code> is "
       "the entry point to every manager in the system, which is what asking to inspect "
       "the vCenter means. And walking a datacenter's folders four levels down produced "
       "<em>'vmodl.fault.NotSupported' object has no attribute 'fault'</em> where a VM's "
       "contents belonged: the collector usually wraps a missing property's fault in a "
       "<code>LocalizedMethodFault</code> and this one arrived bare, so reaching through "
       "it for a <code>.fault</code> that was not there lost the twenty-nine properties "
       "that had been read perfectly well.<br><br>"
       "Last on the layout: the declared type had a column of its own, which is a "
       "column's worth of space taken from the values — the part actually being read. It "
       "rides with the name it belongs to now, <code>rootFolder(Folder)</code>, and the "
       "name column is capped so that one "
       "<code>vim.CustomFieldsManager.FieldDef[]</code> cannot push every value on the "
       "screen off the right-hand side. Same on both surfaces.",
   tag="reported"),

 dict(n=224, area="Layout", title="Twenty-two of thirty-five pane bars still did not fill their pane",
   symptom="Reported on the actions pane: the title and footer backgrounds stop where the "
           "text stops. <em>I thought I asked you to fix this everywhere in the "
           "application.</em>",
   cause="The fix existed — <code>PaneBar</code> pads its text to the widget width for "
         "exactly this — and had been applied to the panes that were complained about. "
         "Everything else was still a plain <code>Static</code>: 22 of the 35 bars in the "
         "app, the actions pane among them.",
   fix="Every bar carrying <code>.pane-title</code> or <code>.pane-hints</code> is a "
       "<code>PaneBar</code>, and a test walks eleven popups asserting both halves: that "
       "no bar is a bare <code>Static</code>, and that each one's rendered width actually "
       "reaches its pane's inner edge.",
   why="Converting the panes that were reported was treating the symptom. The rule the "
       "user set is that the skeleton is enforced rather than remembered, so the check "
       "belongs in the suite — a pane written next month gets it without anyone "
       "remembering this conversation.",
   tag="reported"),

 dict(n=223, area="Inventory", title="No way to ask what an object actually is",
   symptom="Asked for an <code>object.inspect</code> of the kind <code>govc</code> "
           "offers — the type, its attributes and its methods — for a developer who wants "
           "to see the object tree and get at it, in both the CLI and the TUI.",
   cause="Every view in this tool is curated: the fields worth reading, named the way an "
         "operator says them. Nothing answered <em>what is this object</em>, which is the "
         "question you have when a curated view cannot help — what a property is really "
         "called, which privilege a call needs, why a value on screen differs from the API.",
   fix="<code>zcli-vsphere inspect REF</code>, with <code>--path config.hardware</code> "
       "to descend, <code>--methods</code> for the signatures and the privilege each "
       "wants, and <code>--schema</code> for the type alone. In the TUI, "
       "<code>i</code> in the actions pane opens the same thing: arrows move, "
       "<kbd>Enter</kbd> descends, <kbd>←</kbd> comes back, <kbd>M</kbd> shows methods.",
   why="SOAP makes this free. pyVmomi carries the whole VMODL type system client-side — "
       "every managed type knows its properties, their types, whether each is optional "
       "and which privilege it needs — so the type half costs no network at all and only "
       "the values need a vCenter. Those come back in <em>one</em> batched read, which is "
       "what makes descending instant: <code>config.hardware.device.3</code> is already "
       "in memory.<br><br>"
       "Three decisions came out of the implementation. A managed object is a leaf: a "
       "VM's <code>datastore</code> holds real objects and opening one by attribute "
       "access is a round trip per property, so inspecting it is a new inspection, "
       "batched like the first. A refused property is shown as refused — the collector "
       "reports it in <code>missingSet</code> rather than omitting it, and \"you may not "
       "read this\" is not \"this is empty\". And the entry is offered on every type "
       "rather than per table, which is why a datastore or a network has an actions pane "
       "at all — they have no operations of their own.<br><br>"
       "Two pyVmomi traps cost an hour between them, both the same shape: a data object "
       "answers <code>hasattr(x, \"_moId\")</code> and then raises when it is read, and "
       "<code>held == []</code> on a managed object reaches into the other side's "
       "<code>_moId</code> and dies. Both are now positive type tests.",
   tag="reported"),

 dict(n=222, area="Inventory", title="<code>--show</code> hinted at columns that did not exist",
   symptom="Asked how to find out what <code>--show</code> accepts. Its help read "
           "<em>Extra columns, e.g. tags</em>, which implies there are others.",
   cause="There is exactly one — <code>tags</code> — and anything else was silently "
         "ignored: the command succeeded, the column was absent, and nothing said why. "
         "The worst of the three possible behaviours.",
   fix="<code>--fields ?</code> lists what is offered and what it costs, the same question "
       "mark <code>find --fields ?</code> already answers, and an unknown value is a "
       "usage error naming the alternatives.",
   why="Two reports in a row about the same thing — <code>--all-envs</code> that could "
       "not be found and <code>--show</code> that could not be interrogated — are one "
       "report about discoverability. A flag whose valid values live only in the source "
       "is a flag nobody uses.",
   tag="reported"),

 dict(n=220, area="Output", title="The TUI could show you a value; it could not hand you the object",
   symptom="Asked whether the output could be exported as JSON, then — on being shown "
           "that <code>--json</code> has always been there on every CLI command — asked "
           "for the same thing in the TUI, as an option on the Ctrl+Y pane.",
   cause="The copy pane listed values: an address, a MAC, a moref, a path, one key each. "
         "Everything an operator reaches for one at a time, and nothing for the case "
         "where what you want is the object — which on the CLI is one flag.",
   fix="<code>J</code> in the copy pane copies the whole object as JSON, through "
       "<code>render.json_row</code> — the CLI's own contract, not a second shape that "
       "resembles it. Where there is no inventory object behind the values, the console "
       "links, the listed values are the object and <code>J</code> emits those, so the "
       "key means one thing everywhere in the pane.",
   why="The key is uppercase for a reason that is the whole keymap rule in miniature: "
       "lowercase <code>j</code> means <em>down</em> in every list in this app, and a key "
       "that means one thing in one pane and another elsewhere is how a keymap stops "
       "being learnable. <code>J</code> was bound nowhere.<br><br>"
       "The test that matters is not that the key copies something — it is that what it "
       "copies is byte-identical to what <code>zcli-vsphere --json</code> prints for the "
       "same object. Two renderers agreeing today and drifting on the next added column "
       "is the failure worth catching, and the only reason to copy JSON out of a TUI is "
       "to paste it where the CLI's shape is already expected. Written first as a "
       "comparison against a VM row, which failed: the explorer opens on its root, so it "
       "compared the right JSON against the wrong object. It reads the object out of the "
       "pane now.",
   tag="reported"),

 dict(n=254, area="Safety", title="It shut down the vCenter it was talking to",
   symptom="`vm shutdown vcsa -y` against the environment `vcsa` serves. The command "
           "dispatched a guest shutdown, the appliance went down, and the run ended with "
           "<code>unhandled RemoteDisconnected</code>. The vCenter stayed off for three "
           "days and was reported to its owner as an unexplained outage — by me, twice, "
           "while I was the cause.",
   cause="`shutdown` refuses without VMware Tools. An appliance has Tools, so the refusal "
         "did not apply and `ShutdownGuest()` went out. Nothing anywhere knew that the VM "
         "being addressed was the vCenter answering the call, and the disconnect that "
         "followed was reported as a transport fault rather than as the consequence it "
         "was. Worse: the website carried a screenshot of that exact run, captioned as an "
         "example of the tool refusing a guest operation. The exit code 5 in the capture "
         "was not a refusal. It was a vCenter dying mid-call.",
   fix="`shutdown`, `off`, `restart`, `reset` and `destroy` refuse when the target is the "
       "appliance serving the session. Matched on evidence — pyVmomi's own stub knows the "
       "endpoint it is talking to, and that is compared against the guest hostname and "
       "every address Tools reports — never on the name, so another vCenter is still "
       "somebody else's business. `-y` does not skip it: consent was never the missing "
       "part. And the capture tool refuses state-changing verbs outright now, on a "
       "deny-list checked before anything runs, because the judgement "
       "<em>this one refuses anyway</em> is exactly the judgement that was wrong.",
   why="Two failures, and the second is the worse one. The first was running a destructive "
       "command to see what it did. The second was three days of telling the operator "
       "their lab had a mysterious outage while the answer was in a log line I had "
       "written. A tool that can end its own session should say so before it does, and a "
       "screenshot is never a reason to touch an estate.",
   tag="reported"),

 dict(n=255, area="Output", title="`--json` was a picture of a number",
   symptom="Reported across seven commands in a row: <code>\"evc\": \"—\"</code>, "
           "<code>\"hosts\": \"3\"</code>, <code>\"cpu\": \"56 GHz\"</code>, and "
           "sections carrying block characters — <code>\"used\": \"█░░░░░░░░░  18%\"</code> "
           "— plus a host topology drawn with box-drawing characters inside a JSON string.",
   cause="Two halves, and each looked fine from where it was written. List columns fell "
         "back to the display value when a column declared no machine one, so fifteen "
         "columns were right and the rest were pictures. Sections were worse by design: "
         "`--json` serialised the *printed* rows, because that is what guaranteed the CLI "
         "showed everything the page did. Parity was bought by shipping the drawing.",
   fix="Every column declares a machine value: counts as numbers, quantities in vCenter's "
       "own units, `null` for an unset EVC mode or an unlimited resource limit rather than "
       "an em dash or the word. Every type with sections builds its payload from the "
       "sources the printed rows read — the collected properties, the batched reads, the "
       "shared helpers — so a switch carries its uplinks and portgroups as lists and a "
       "percentage is a number. Two tests walk the descriptors and every payload, "
       "rejecting any string that carries a drawing or is a number wearing quotes.",
   why="The operator's own framing was the argument: a JSON object should host structured, "
       "nested keys and values <em>as any API would use later on</em>. Half-fixing it was "
       "tempting — strip the glyphs, keep the strings — and would have produced "
       "<code>\"8%  1.48 / 18.56 GHz\"</code>, which is a sentence about a number rather "
       "than a number.",
   tag="reported"),

 dict(n=256, area="Inventory", title="A VM in a vApp had a path that was not a path",
   symptom="`ls` and `--json` gave every VM inside a vApp a path of "
           "<code>/its-own-name</code> — one segment, no datacenter, no folder.",
   cause="vCenter reports **no** `parent` for a vApp member: the vApp arrives in a separate "
         "`parentVApp` field. The walk that builds every inventory path follows `parent`, "
         "so it stopped at the first step and emitted a single segment.",
   fix="Adopt them before the walk — one extra batched read over virtual machines, and "
       "only when a parentless object exists, which outside a vApp is none of them. An "
       "estate with no vApps pays nothing.",
   why="A path that is not a path is worse than no path: it looks usable and resolves to "
       "nothing in whatever reads it next. The test of the fix was not that the string got "
       "longer — it was that "
       "<code>vm info /dc/host/Cluster/Resources/zpod-cloud/zcore</code> now resolves.",
   tag="reported"),

 dict(n=257, area="UX", title="Which vCenter answered was never on screen",
   symptom="A path copied from one environment, run without `-e`, answered `no object at "
           "/provider-dc/vm/Discovered virtual machine/duplicate-name`. Reported as \"this "
           "doesn't work\". The path was right; the default environment was a different "
           "vCenter, and neither the command nor the error said so.",
   cause="Two gaps that only meet in this case. The path-based not-found never named the "
         "environment — the name-based one beside it always had — and a run that picks the "
         "default announces nothing, so the only clue was an error pointing at the path.",
   fix="The error names the environment, and where the local index holds that path under "
       "another one it says which: <em>that path is on `provider` — add -e provider</em>, "
       "worked out without connecting to anything. And a run that chose its own vCenter "
       "says so in one muted line before the first answer — silent when you named one, "
       "under `--all-envs`, under `-q`, under `--json`, and in the TUI, whose header "
       "carries it on every screen anyway.",
   why="It took twenty minutes to establish that neither the space in <em>Discovered "
       "virtual machine</em> nor the duplicate VM name was involved, because the error "
       "pointed at the path. An error that names what it looked at but not where it looked "
       "sends the reader to the wrong half of the problem.",
   tag="reported"),

 dict(n=258, area="TUI", title="A hidden spinner hung the entire test suite",
   symptom="After adding an inline loading spinner to the detail page, the TUI test file "
           "stopped finishing. Not a failure — no output at all, for twenty minutes.",
   cause="The spinner was mounted once and hidden with `display = False`, keeping its "
         "12 fps refresh timer alive. An app with a timer is never idle, and "
         "`pilot.pause()` waits for idle: the suite was waiting for a quiet moment that "
         "could not come. Textual then compounded it — stopping a timer by setting "
         "`auto_refresh = 0` raises `ZeroDivisionError` from inside its own timer, because "
         "it divides by the interval. `None` is how you stop one.",
   fix="`Spinner.spin(on)` shows the widget and starts the animation together, and stops "
       "both together. A hidden spinner costs nothing.",
   why="Two hangs in one week, from opposite directions: this one, and a settings test "
       "walking tabs with `while screen.tab != wanted: press('right')` after `right` "
       "stopped changing tabs. A test that hangs is worse than a test that fails — it "
       "takes the suite with it and says nothing about which line is wrong. Both loops are "
       "bounded now.",
   tag="caught-by-test"),

 dict(n=259, area="TUI", title="The explorer took itself off the screen to refresh",
   symptom="A clone finishing or a vMotion landing dropped the whole explorer pane into "
           "`[spinner] loading …` and brought it back — on an operation whose point is "
           "watching it happen.",
   cause="`build()` cleared the tree and raised the spinner every time, because it was "
         "written for the one case where that is right: the first load, when there is no "
         "branch on screen and a silent empty pane reads as broken. Every rebuild "
         "afterwards went through the same door.",
   fix="A rebuild of a tree that is already drawn keeps it: the old tree stays up while "
       "the rows are fetched, and the new one replaces it in a single paint with the "
       "cursor and expansion restored. `on_mount` is the only caller that still clears, "
       "and a test holds it to exactly one.",
   why="The spinner is for having nothing to show, not for being busy. Stated once in the "
       "code, because the same instinct will reach for it again.",
   tag="reported"),

 dict(n=219, area="Output", title="The TUI could be shown to someone; the CLI could only be pasted",
   symptom="Asked for an SVG output option on the CLI, matching the screenshots the TUI "
           "produces. A terminal session that shows a fault is a screenshot away from a "
           "ticket; a CLI run was a wall of text with the colour stripped out of it.",
   cause="Rich can export what a console printed, but only if the console was built "
         "recording — the decision is made in the constructor and a console already handed "
         "out cannot start. Ours is a module-level singleton created on first use, which "
         "in a CLI run is well before the option that asks for the export is parsed.",
   fix="<code>--svg PATH</code> on the root callback, which sets the flag and drops any "
       "console built earlier so the next one records. The file is written from a "
       "<code>finally</code> in the entry point, and the confirmation goes to stderr so "
       "stdout stays exactly what it was.",
   why="Reported straight after it shipped: on a 225-column terminal the export was "
       "225 columns of panel border around sixty columns of output — correct, and mostly "
       "empty. Rich's recorder keeps text already laid out for the width it was printed "
       "at, so nothing can be re-flowed and cropping the picture would not help: the "
       "panel border genuinely reaches the far edge. The console now keeps the "
       "<em>renderables</em> instead, measures what they need — Rich's maximum "
       "measurement is the width at which nothing wraps, which for an expanding panel is "
       "its content plus its borders — and draws them again into a console exactly that "
       "wide, capped at the real terminal so the picture never shows a layout nobody saw. "
       "The same command now exports the same picture from any terminal: 63 columns "
       "rather than 225.<br><br>"
       "Three things were wrong first, and each is the same lesson from a different "
       "angle: where the code sits decides what it does.<br><br>"
       "The helper was inserted between <code>@app.callback</code> and the function it "
       "decorated, so the helper <em>became</em> the callback and every global option — "
       "<code>-e</code>, <code>--json</code>, all of them — silently vanished from "
       "<code>--help</code> while still working. Then the export written after "
       "<code>app()</code> never ran, because Click leaves by raising "
       "<code>SystemExit</code>; a <code>finally</code> is the only placement that "
       "catches the failing runs, which are the ones worth exporting. And "
       "<code>--json</code> prints straight to stdout on purpose, so nothing reaches the "
       "recorder — the two together are refused with a sentence rather than writing a "
       "blank picture and reporting success.<br><br>"
       "Writing the tests found a fault in the test harness itself: the stub standing in "
       "for <code>_bulk</code> returned bare rows where the reporter unpacks "
       "<code>(row, text)</code> pairs, so every <em>confirmed</em> destroy in the suite "
       "actually died with exit 5 in the reporter. Nothing noticed, because those tests "
       "only counted what the stub was handed. The first test to look at the output "
       "afterwards found it.",
   tag="reported"),

 dict(n=260, area="Design", title="The fourth kind of pane was a modal with a path in its title",
   symptom="Two use-case pages sat CLI-only for a year with the same excuse written beside "
           "them: a file browser is a fourth kind of pane and <code>design/tui.md</code> "
           "describes three. Then the guest-operations work needed one — <kbd>f</kbd> on a "
           "VM, its filesystem over VMware Tools — and the excuse had to be either honoured or "
           "examined.",
   cause="The excuse was about the body, and nothing in a file listing is a new body. What "
         "was new was two more meanings for the arrows — <kbd>⏎</kbd> into a directory, "
         "<kbd>←</kbd> back up — and a title that moves. Neither is a shape; both are "
         "gestures the inventory tree and the object inspector already carry.",
   fix="<code>zcli_files</code>: a <code>zcli_modal</code> whose body is a list you walk, "
       "with the path in its title, written into the spec before the pane was. <kbd>←</kbd> "
       "up one directory is declared the same gesture as <em>back</em> in "
       "<code>tools/keymap.py</code> rather than an exception, so the one-meaning guard holds "
       "without a new pair in its list. The write keys are <kbd>u</kbd> and <kbd>m</kbd>, "
       "which open a prompt, and <kbd>D</kbd>, uppercase because <kbd>d</kbd> already means "
       "three things and this one reaches the red confirm, never the guest.",
   why="The skeleton guard that walks every pane proves it is the same shape as the others, "
       "which is the argument the spec makes in one sentence. The ONE_SURFACE_ONLY excuse for "
       "the datastore pages was rewritten rather than deleted — those pages are still "
       "CLI-only — to say that the shape now exists and wiring it to a datastore's browser "
       "is a follow-up to take deliberately. The three guest panes landed with four pictures "
       "and twenty-five contract tests, and the first picture caught a wrapped command line "
       "that read as a second process: Textual's <code>Static</code> drops Rich's "
       "<code>no_wrap</code>, so the rule is CSS.",
   tag="design"),

 dict(n=218, area="Testing", title="One hundred and fourteen commands, one of them ever run",
   symptom="Asked whether every CLI and TUI use case has a test. Measured rather than "
           "guessed: 114 CLI commands and exactly one of them — <code>vm xvmotion</code> — "
           "is ever invoked by a test. 31 TUI screens, 14 of them driven with real "
           "keystrokes.",
   cause="Not neglect: the layer beneath is covered well, and the structural checks are "
         "strong — every TUI action has a CLI command, every command exists and has help, "
         "every advertised key is bound. What none of that runs is a command. The faults "
         "that live in one are argument parsing, refusals that stop firing, and output "
         "that changed shape.",
   fix="A harness that invokes through <code>main()</code> — where a "
       "<code>ZcliError</code> becomes the message and exit code an operator actually "
       "gets — and records at <code>_bulk</code>, the funnel every acting command passes "
       "through. Started with the commands that destroy: a listing that breaks is visible "
       "immediately, a confirmation that stops asking is not.",
   why="The first eight tests found a real fault in the first command they touched. "
       "<code>vm rm</code> declared <code>refs</code> as required, so "
       "<code>vm rm --filter zbox</code> was impossible — the option was advertised on "
       "the one command where matching a pattern matters most, and unusable on its own. "
       "Every other command taking <code>--filter</code> makes the argument optional; "
       "this one did not, and nothing had ever run it to find out.<br><br>"
       "Two of the tests were wrong before they were right, and both mistakes are worth "
       "keeping. Patching <code>ops.destroy</code> did nothing, because the power commands "
       "capture their function when they are registered at import time — recording at the "
       "funnel is the fix. And a guard written to refuse an empty destroy turned out to be "
       "unreachable: <code>_targets</code> already refuses, with better wording. The test "
       "proved the new code dead, which is the second-best thing a test can do.",
   tag="reported"),

 dict(n=200, area="Alarms", title="The vCenter's own alarms belonged to no page",
   symptom="Reported from a production vCenter: a critical <em>Certificate Status</em> alarm "
           "appeared in the Alarms view and nowhere else.",
   cause="Every detail page asks its managed object for its triggered alarms, and the "
         "vCenter row has no managed object to ask — its row is built rather than "
         "collected. So <code>_alarm_block</code> returned nothing, for the one object "
         "whose alarms are about the vCenter itself.",
   fix="<code>vcenter_alarms</code> finds them by entity instead, matching the root folder "
       "two ways because it goes by two names: pyVmomi calls it <code>Folder-group-d1</code> "
       "and the client shows it as the vCenter's hostname. Only its own — a page listing "
       "every VM's alarm would bury the handful that are actually about the vCenter.<br><br>"
       "<strong>That was only half of it, and the operator said so:</strong> the alarm was "
       "still missing from the Alarms view. <code>CreateContainerView(rootFolder, …)</code> "
       "returns what is <em>inside</em> the container — a container is never a member of "
       "its own view — so every entity in the inventory was read except the one these "
       "alarms hang from, and they appeared in this tool nowhere at all while sitting in "
       "red in the vSphere client. The root folder is now read explicitly, and labelled "
       "with the vCenter's hostname rather than with the \"Datacenters\" the API answers, "
       "because that is where the operator remembers seeing it.",
   why="These are the alarms least likely to be noticed and most likely to matter: "
       "certificate expiry, database health, a full log partition. The fixture had no "
       "vCenter-level alarm, which is why nothing caught it. Worse, the first fix's test "
       "passed for the wrong reason — the fixture supplies its alarms directly rather than "
       "through the collector, so it could not exercise the collection bug at all, and the "
       "alarm it gained was labelled with the hostname rather than the \"Datacenters\" a "
       "real vCenter answers, which made a name match succeed that never fires in "
       "production. Both are fixed: the fixture now says what the API says, and the "
       "regression test stands up a session that behaves like a real one — a view that "
       "excludes its own root, and a root with an alarm on it. Reverting the fix fails it.",
   tag="reported"),

 dict(n=261, area="Guardrails", title="A dry run that destroyed, and a guard that reached a third of its registry",
   symptom="An audit of the code against <code>design/</code>, asked for after the "
           "<code>find --fields</code> bars: <em>any other inconsistencies around our design "
           "guidelines?</em> Among the answers, <code>--dry-run vm rm</code> listed what would "
           "be lost, asked y/N, and destroyed the VM; <code>vm disk list</code> crashed on every "
           "run without <code>--json</code>; and a host, vApp, folder or template on the "
           "<code>protected</code> list could be put into maintenance, shut down, removed or "
           "deleted without a word.",
   cause="The dry-run sweep derives its list from the commands that <em>read</em> the flag, "
         "which is exactly why a command that ignored it was invisible to it — the same gap "
         "<code>vm move</code> fell through before. <code>vm disk list</code> had one test, "
         "and it read the payload. And the guard's registry, <code>ops.IMPACTING</code>, named "
         "verbs that no command called the guard for: enforcement is only as good as the "
         "commands that call it, and the coverage test AGENTS.md §8b described had never been "
         "written.",
   fix="Fifteen commands gained a dry run. A second derived test walks the other side — every "
       "command whose body reaches a mutating funnel must read the flag, or be excused by name "
       "with a reason — so the class of bug is closed rather than the instance. Every verb in "
       "the registry reaches <code>refuse_protected_rows</code> before its plan and its "
       "prompt, on both surfaces: the CLI commands call it, the TUI greys the entries, and the "
       "services pane refuses in place. The registry names the verbs the tool has — the host's "
       "<code>restart</code> and <code>stop</code>, which named commands that never existed, "
       "are gone. The coverage test exists: it walks the registry to the commands and panes "
       "that carry each verb and fails for one that asks before it refuses.",
   why="Both bugs are the kind a passing suite hides, and both were found by reading the "
       "design rather than the tests. A sweep derived from the code it sweeps cannot see what "
       "the code omits; the second derivation reads the other side of the same fact, and the "
       "two together leave nowhere for a silent command to stand.",
   tag="audit"),

 dict(n=262, area="Guardrails", title="Two surfaces, two sentences, and one of them asked nothing",
   symptom="The TUI confirmed <em>power on</em>, <em>shutdown</em>, <em>restart</em>, every "
           "vApp power verb, <em>enter maintenance</em> and a cross-vCenter migration; the "
           "command line ran each of them unasked. Where both asked, they asked in different "
           "words — a dash in one, a comma in the other; three wordings for one template "
           "destroy.",
   cause="Each surface wrote its own sentence at the point of use, and the CLI's power verbs "
         "carried a <code>destructive</code> flag that decided whether to ask at all. The "
         "design had said the same thing on both pages all along: every operation that "
         "changes something asks, the gentle ones included, in the same words.",
   fix="The sentence lives in the library once — <code>ops.CONSEQUENCE</code> and its siblings "
       "— and both surfaces read it; a parity test maps every confirming action and prompt to "
       "its sentence. The CLI asks before the gentle verbs and takes <code>-y</code>. "
       "<code>--confirm NAME</code>, a second way past the typed-name confirmation on five "
       "commands, is removed: <code>-y</code> is the only one. Named in the changelog's "
       "Breaking section, because a script without <code>-y</code> now stops where it ran.",
   why="A guest shutdown is polite to the operating system and abrupt to whoever is using "
       "what it serves. That sentence was already in the pane; the command line had simply "
       "never been held to it. <code>--children</code> on <code>snapshot rm</code> and "
       "<code>--force</code> on a sync stay: each chooses what the command does and still "
       "lists everything that goes before asking, which is the rule those flags exist for.",
   tag="audit"),

 dict(n=263, area="Theme", title="The roles were declared, and the call sites kept picking hues",
   symptom="The update arrow was still green in <code>host list</code>, the environment pane, "
           "the host page and <code>lifecycle</code> — <code>theme.py</code> had recorded the "
           "decision for orange, naming the first two of those sites, six weeks earlier. A "
           "disconnected NIC was orange, grey or red depending on the command. <code>●</code> "
           "meant <em>default</em> in <code>env list</code> and <em>connected</em> in the TUI's "
           "pane. The moref on every CLI page was plain ink.",
   cause="A role is only a role where it is read. Seventy-odd sites named a hue — "
         "<code>\"accent\"</code>, <code>theme.AMBER</code>, <code>\"muted\"</code>, "
         "<code>theme.GREEN</code> — where <code>ENV</code>, <code>AGE</code>, "
         "<code>UPDATE</code> or <code>MOREF</code> existed, and most looked right because the "
         "hue happened to match that day.",
   fix="Each site reads the role. The visible ones changed colour; the invisible ones — about "
       "forty environment names and ages — now follow a palette change. One snapshot-age ramp "
       "instead of three; one task-state table; a VLAN goes through the one function that "
       "knows a trunk from <code>mixed</code> wherever it is drawn. A test file asserts each "
       "role at its site and sweeps the source for the patterns that drifted.",
   why="The theme's own comment was the audit's best witness: it said what had been decided "
       "and where it had not landed. A decision recorded beside a hue is still a decision "
       "nobody enforced; the sweep is what makes it one.",
   tag="audit"),

 dict(n=264, area="Layout", title="Capped where the design said uncapped, cut where it said measured",
   symptom="Every TUI list column was capped — a name at forty, the rest at the declared "
           "width — so <code>dvportgroup-11738</code>, a distributed switch's full name and a "
           "guest with its version lost their tails in the list views while the command line "
           "showed them whole. Portgroup names were cut at 34 or 40 in the NIC pane, in "
           "<code>vm net targets</code> and in the child picker, silently; the Ctrl+K palette "
           "cut at six different constants; three bars were drawn at a width somebody picked.",
   cause="A cap defended as protecting a narrow terminal, on a <code>DataTable</code> that "
         "scrolls sideways — <code>design/tui.md</code> names the cap as the bug. The "
         "hand-drawn panes measured their columns and then capped the measurement, which is "
         "a guess with a measurement in front of it.",
   fix="<code>objects.column_width</code> measures and stops. The NIC pane, the picker and "
       "the palette measure against the pane they are in and end a longer value in "
       "<code>…</code>; the palette budgets its columns so a row never wraps. "
       "<code>vm net targets</code> becomes the grid <code>vm net list</code> already was. "
       "The task, template and Search bars take the room the screen has, as the list views' "
       "do.",
   why="The palette taught the one real constraint: a <code>Static</code> drawing several "
       "columns wraps when a row is wider than its pane, and a wrapped row breaks the "
       "line-to-row map the cursor and the mouse read. So the block manages its widths — "
       "measured, budgeted, elided with a marker — rather than being capped or left to grow.",
   tag="audit"),

 dict(n=265, area="Keys", title="A footer offering keys through a migration, and five spellings of leaving",
   symptom="The xvMotion wizard kept offering <em>→← phase · enter migrate · r check again · "
           "esc close</em> while the copy ran, and after it finished Enter only ever said "
           "<em>already running</em>. The mount panes closed mid-task with a static footer. "
           "The alarms footer said <em>hide acknowledged</em> after it had hidden them. The way "
           "out was spelled <code>esc/q</code>, <code>q/esc</code>, <code>esc/q/←</code>, "
           "<code>n / esc</code> and <code>esc</code>.",
   cause="A busy flag that was set and never cleared; footers written once in "
         "<code>compose</code> and never told what changed; each pane spelling its own keys. "
         "The design has one busy sentence, one spelling, and a footer that says what a key "
         "does <em>now</em>.",
   fix="The wizard and the mount panes say the busy sentence, refuse <code>esc</code> until "
       "done, and come back to idle. The alarms footer says what <code>A</code> does next; "
       "the NIC pane offers the toggle that applies; <code>r refresh</code> is listed where "
       "it was bound. <code>q/esc</code> where both close, <code>⏎</code> in a pane's footer "
       "and <code>enter</code> in a screen's, as the design draws them. A test drives the "
       "busy states and holds the spellings.",
   why="A footer still offering keys during a task is a footer offering keys that do "
       "nothing — the design's own sentence. Seventy-six pictures changed and every change "
       "was a footer word, which is what a consistent spelling looks like when it lands.",
   tag="audit"),

 dict(n=266, area="Panes", title="A spinner for one pane, drawn over the whole terminal",
   symptom="The process pane got its spinner in the morning — <em>x-t takes time to load and "
           "there is no feedback</em> — and by the afternoon: <em>your loading fix is not scoped "
           "to the x-t window but the whole screen, that is very wrong.</em> Opening the pane "
           "greyed out the explorer behind it and put Textual's indicator in the middle of the "
           "terminal, beside the pane's own spinner line.",
   cause="The pane's flag was called <code>loading</code>. Every Textual widget has a reactive "
         "of that name, and setting it on a <em>screen</em> mounts the framework's "
         "<code>LoadingIndicator</code> over the screen — the whole terminal, for a modal. The "
         "inspector had carried the same name for a set of paths since it was written, harmless "
         "only because an empty set is falsy. And the rule had never been written: other panes "
         "said <em>reading…</em> in a sentence that did not move, and the NIC pane said "
         "<em>this VM has no network adapters</em> while vCenter was still being asked.",
   fix="The flag is <code>reading</code>, the inspector's set is <code>reading_paths</code>, and "
       "a test fails any screen that assigns <code>self.loading</code> again. Then the rule, as "
       "<code>zcli_wait</code> in the design: a wait is drawn inside the pane that waits, names "
       "what it is reading, keeps what is already in hand, and never shows an empty state before "
       "the answer. The guest lists, the NIC pane, the inspector, the events pane, the release "
       "feed and both migration pre-flights draw <code>widgets.waiting</code> on the spinner's "
       "cadence, and a second test fails any pane that reads in a worker and shows neither that "
       "nor its table's own indicator.",
   why="A spinner inside a pane says <em>this is being read</em>; a spinner over the whole "
       "screen says <em>somewhere, something</em>, which for the operator is the same as "
       "nothing — they cannot tell which key did it or whether the next will be taken. Scoping "
       "the wait to its pane is what turns it into information. Found on the way: twelve "
       "entries in this book shared a number with an earlier one, five of them from the audit "
       "the day before — the same mistake in a different place, and <code>id=\"issue-n\"</code> "
       "twice on one page. They are renumbered, and a test holds the numbers unique.",
   tag="audit"),

 dict(n=267, area="Design", title="Three bars, and a sentence on the third",
   symptom="<em>Why for mem consumed we add the text &ldquo;on the host&rdquo; at the end? Make it "
           "consistent with the previous lines and clean it.</em> Under <code>cpu</code> and "
           "<code>mem active</code>, which end at their figures, the third line read "
           "<code>2.1 / 4.0 GB on the host</code>.",
   cause="Issue&nbsp;51 took consumed memory off the gradient because 100% is a VM's ordinary "
         "steady state, and added the gloss to say which memory this was. The flat bar already "
         "says that; the words made one row of three a different kind of row.",
   fix="The gloss is gone on both surfaces and the layout helper has one form of the figures "
       "instead of a long one that dropped the words when the line would not fit.",
   why="A block of parallel rows is read in one pass only while the rows are parallel. The "
       "explanation belongs in the design, where it is, not on every page.",
   tag="reported"),

 dict(n=268, area="Design", title="The same fact as an arrow in the pane and a sentence on the command line",
   symptom="<em>Why do we have the text &ldquo;a NIC is on this one&rdquo; instead of our yellow "
           "arrow? I thought this was part of the design doc.</em> <code>vm net targets</code> "
           "ended the NIC's current portgroup row with a green sentence; the NIC pane ended "
           "the same row with an amber <code>←</code>.",
   cause="It was not in the design doc. Three panes — the NIC picker, vMotion and Storage "
         "vMotion — had settled on the arrow, and said so to each other in code comments, "
         "which is where a rule goes to be missed by the next surface. Green was wrong "
         "twice over: it is the colour of a result, and nothing had happened.",
   fix="The command prints the arrow in the last column, in amber, and the rule is written "
       "where the other glyph rules are: <code>←</code> marks where the object is now, on "
       "both surfaces, never a sentence. The CLI test now stubs a NIC and holds the mark.",
   why="A rule that lives in a comment is a rule for the file it is in. The design is the "
       "one place the next command reads before it draws.",
   tag="reported"),

]

# Features, grouped, with what proves each one works.
FEATURES = [
 ("Foundation", [
  ("Packaging", "Installable <code>zcli_vsphere</code> package plus a PEP 723 shim; both entry points verified. "
   "A test fails the build if the two dependency lists diverge."),
  ("Encrypted config", "Fernet-encrypted store, <code>0600</code> keyfile repaired on load, flag &gt; env var "
   "&gt; config precedence, secrets redacted at every log sink."),
  ("Batched collector", "One <code>RetrievePropertiesEx</code> per type; the path index for the whole "
   "inventory costs two calls. A live test asserts reading VMs takes ≤3 collector calls and that a second "
   "read is free."),
  ("Object registry", "Eleven <code>ObjectType</code> descriptors drive the CLI tables, TUI lists, explorer, "
   "palette, <code>find --type</code> and <code>--json</code>. Adding a type is one record."),
  ("Identity", "Name, inventory path, relative path, moref or glob — with a hard refusal on ambiguity, since "
   "vSphere allows duplicate names."),
 ]),
 ("Read-only surface", [
  ("Inventory", "<code>vm</code> <code>host</code> <code>cluster</code> <code>net</code> <code>ds</code> "
   "<code>vapp</code> — <code>list</code> and <code>info</code>, with <code>--filter</code> "
   "<code>--sort</code> <code>--limit</code> <code>--tag</code> <code>--show</code> <code>-l</code> "
   "<code>-i</code> <code>--json</code>. <code>info</code> carries every section its detail page draws "
   "and <code>--section</code> picks from them; <code>--section&nbsp;?</code> lists what an object has."),
  ("Asked of the estate", "Every reading command takes <code>-e \"cloud, timetest\"</code> or "
   "<code>--all-envs</code>, before or after the command, and answers for all of them at once with an "
   "<code>ENV</code> column:<br>"
   "<code>zcli-vsphere -e \"cloud, timetest\" updates</code> — what is behind on every vCenter and host<br>"
   "<code>zcli-vsphere -e \"cloud, timetest\" vm list --filter zbox</code> — the VM, wherever it lives<br>"
   "<code>zcli-vsphere -e \"cloud, timetest\" find 10.60.60.54</code> — an address off a firewall log<br>"
   "<code>zcli-vsphere -e \"cloud, timetest\" find 98:0a:82</code> — a MAC off a switch port, or the last "
   "three octets of one<br>"
   "An environment that will not answer is a warning beside the table, and a search falls back to its "
   "cached index with the age on the row. Commands that <em>act</em> refuse a list — see issue&nbsp;249."),
  ("Navigation", "<code>ls</code> walks one path level govc-style; <code>find</code> searches every type "
   "grouped by type."),
  ("Structured info", "<code>vm info</code> in fixed sections with aligned label columns and real tables for "
   "per-device rows."),
 ]),
 ("Templates and the core workflow", [
  ("OVF parsing", "Descriptor read from a ranged GET — 2 MB was enough for the real 0.94 GB appliance — "
   "parsed with stdlib ElementTree. No SDK."),
  ("Catalog", "<code>template add/list/info/inspect/set/edit/refresh/rm/cache/status</code>, with short "
   "property keys (<code>ipaddress</code> → <code>guestinfo.ipaddress</code>) and <code>file://</code> URLs."),
  ("Sync", "<code>template sync</code> imports over an <code>HttpNfcLease</code>, sets vApp properties and "
   "marks the result as a template. <strong>Verified: 0.94 GB in 68 s.</strong> "
   "<code>force-sync</code> replaces via rename → import → delete, so a failure never leaves you with "
   "neither. <strong>Verified: 1 m 50 s.</strong>"),
  ("Deploy", "<code>vm deploy</code> clones with property provenance (flag &gt; catalog &gt; template &gt; "
   "OVA), <code>--count</code> with <code>{n}</code> expansion that skips taken names, "
   "<code>--wait-for-ip</code>. <strong>Verified: properties confirmed present on the clone.</strong>"),
 ]),
 ("Operations", [
  ("Power and guest", "on / off / shutdown / restart / reset / suspend. Guest operations <em>refuse</em> "
   "without Tools rather than quietly pulling the cord."),
  ("Network adapters", "<kbd>x</kbd> <kbd>w</kbd> on a VM, or <code>vm net set</code>: every NIC with its "
   "MAC and portgroup, then the portgroups that VM\'s <em>host</em> can see — typed at, not arrowed "
   "through. <code>vm net targets</code> prints the same list. <strong>Verified: a NIC moved from a "
   "distributed portgroup to a standard one and back, through the pane, read back from vCenter each "
   "time.</strong>"),
  ("Snapshots", "REMOVED — see issue 58. Reverting or deleting a snapshot destroys state nothing else "
   "recovers, and the operator judged the risk of exposing it at all to outweigh the convenience. "
   "Formerly: create / tree / revert / rm / rm-all, with the current marker, chain-depth warning and "
   "quiesce degradation reported."),
  ("Networking", "The std ↔ dvpg backing branch, chosen from the <em>target's type</em>. "
   "<strong>Verified both directions</strong> against a purpose-created standard portgroup."),
  ("Storage and hardware", "disk add (creating a controller if needed) / grow / shrink refusal; CPU and "
   "memory with hot-add branching; ISO mount and eject."),
  ("Host services", "<code>host service list|start|stop|restart|enable|disable</code> over "
   "<code>ServiceSystem</code>, mirroring <code>govc host.service</code>. Running state and boot policy "
   "are reported separately, because starting SSH without setting its policy is why it disappears after "
   "the next reboot."),
  ("Keystrokes", "<code>vm keys</code> over <code>PutUsbScanCodes</code> with an ordered item sequence, "
   "<code>@wait</code>, raw <code>@0xNN</code> codes, scripts and saved macros. All-or-nothing encoding. "
   "<code>vm screenshot</code> closes the loop."),
  ("vApps", "Ordered power with the group sequence reported, <code>order-set</code> via "
   "<code>UpdateVAppConfig</code>, membership, properties, IP policy, clone, and a destroy that requires "
   "typing the name."),
  ("Export", "<code>vm export</code> / <code>vapp export</code> to OVA or an OVF directory, with a SHA-256 "
   "manifest. <strong>Verified: our own export re-reads through our own parser.</strong>"),
  ("Tags", "A lazily-created <code>httpx</code> REST client. Single-cardinality categories replace and "
   "<em>say which tag they replaced</em>. One batched association fetch serves any number of filters."),
 ]),
 ("TUI", [
  ("Environment manager", "Full CRUD on <kbd>Ctrl+E</kbd>, streamed probe steps, and the screen a first run "
   "lands on — previously an error telling you to go and use the CLI."),
  ("Explorer", "One tree, four hierarchies, per-lens parenthood, live detail pane, path and moref always on "
   "screen with <kbd>y</kbd>/<kbd>Y</kbd> to yank."),
  ("Flat lists", "One widget parameterised by object type. Two of them now — Networks and Storage — because "
   "the explorer covers the rest and a flat list of the same rows with less context was a second way to do "
   "one thing. Neither has a selection gutter: bulk operations on datastores and portgroups are how one "
   "mistake becomes many."),
  ("Advanced search", "Every object at once, filtered as you type, with <kbd>Ctrl+F</kbd> choosing which "
   "types are in the table, which fields are columns and what it is sorted by — the same three controls "
   "<code>find</code> takes as <code>--type</code>, <code>--fields</code> and <code>--sort</code>. Fields "
   "are offered once a type is chosen, because objects of different types share none."),
  ("Palette", "<kbd>Ctrl+K</kbd> over every type, grouped in fixed order, three rows per group naming what it "
   "hid, prefix scoping."),
  ("Cluster deep detail", "Aggregate CPU, <strong>consumed and active memory shown separately</strong> "
   "(they routinely differ by 3-4×, and a capacity decision needs both), network throughput, and the full "
   "DRS and HA configuration decoded — automation level, migration threshold in words, admission-control "
   "policy, isolation response. Per host, all four metrics — CPU, consumed, active and network — form a "
   "table with a gradient bar each, so the gap between consumed and active is something you see rather "
   "than something you calculate. The table folds onto two lines per host when the terminal is too "
   "narrow for it, and folds back on resize."),
  ("Alarms &amp; tasks", "<kbd>4</kbd> lists every triggered alarm worst-first with severity colouring, each "
   "carrying the same type marker the tree uses; <kbd>5</kbd> is a recent-tasks pane with progress bars. "
   "Alarms also appear at the top of any object's detail page."),
  ("Pushed task updates", "<kbd>5</kbd> does not poll. A dedicated property collector blocks in "
   "<code>WaitForUpdatesEx</code> and vCenter pushes every state and progress change as it happens — "
   "<strong>0.04 s</strong> to the first update against up to 2 s before, and an idle pane costs nothing "
   "at all. Falls back to polling with a visible warning if the filter cannot be created."),
  ("Host deep detail", "A host opens onto its full configuration: a <strong>network topology</strong> "
   "diagram showing portgroups fanning into each switch and out to its uplinks, every physical NIC with MAC, "
   "speed, driver and which switch it serves, VMkernel ports with addresses, MTU and which services "
   "(management, vMotion, vSAN) they carry, storage adapters and every LUN. Fetched on open, so the host "
   "<em>list</em> stays one batched call."),
  ("VM dashboard", "A VM opens onto live CPU, active and consumed memory, storage committed against "
   "provisioned, network and per-disk read/write throughput with storage latency, and uptime — each bar a "
   "percentage of that VM's own allocation. Read from <code>quickStats</code> and one "
   "<code>QueryPerf</code> for the object being viewed, deliberately not from the property set the list "
   "views collect for hundreds of VMs at once."),
  ("Object detail &amp; actions", "<kbd>Enter</kbd> opens a full per-type view — identity, a dedicated "
   "<strong>VMware Tools</strong> block (status, build, currency decoded from the raw enum, whether guest "
   "operations are available, every reported address), resources, every NIC and disk, snapshots and OVF "
   "properties — beside an actions pane. Actions are declared as data, know their "
   "own preconditions, and say <em>needs on</em> rather than failing when pressed. "
   "<strong>Verified: powering a real VM on from the screen, and the confirmation before a hard power off.</strong>"),
  ("Copy anything", "<kbd>Ctrl+Y</kbd> lists every value on the object worth pasting elsewhere — IPs, "
   "MACs, hostnames, UUIDs, the inventory path — one keystroke each. Blank and duplicate values are never "
   "offered."),
  ("Discoverability", "Every footer names <kbd>^E</kbd> for environments and <kbd>^T</kbd> for templates, and "
   "<kbd>?</kbd> opens a help overlay grouped by task. A search result opens the object itself."),
  ("Update check", "<kbd>6</kbd> lists this vCenter and every host with the newest build available "
   "<em>on the release line each is already on</em> — 7.0 U3w for a 7.0 host, never 8.0, and never 9.1 "
   "for a 9.0 vCenter. The same arrow appears in the host list's <code>VER</code> column and on the "
   "host's own page. Information only: there is no <code>--apply</code>, because this tool does not "
   "upgrade a vCenter and a screen that offered to would be lying. Data is the Virten community feeds, "
   "read from a file beside the config — nothing is fetched until you press <kbd>r</kbd>, and no data "
   "reads as <em>no release data</em> rather than as up to date."),
  ("Density", "Mostly a matter of switching Textual's defaults <em>off</em>: zeroed padding, one-cell "
   "scrollbars, restyled table cursor, disabled tree guides, custom one-line chrome."),
 ]),
 ("The two published pages", [
  ("Built, never written", "Both the website and this book are generated from the repository: every "
   "screenshot is an SVG export pulled out of the snapshot suite by test name, so a screen cannot be "
   "shown here unless a test renders it, and the keymap on the website is generated from the "
   "application's own bindings after a hand-written copy drifted three times."),
  ("Search", "The website is one long page, so it carries a client-side search: <kbd>/</kbd> or "
   "<kbd>Ctrl+K</kbd>, every part and subsection indexed <em>from the rendered DOM</em> rather than from "
   "the source data — which is what lets it find the generated keymap, and what stops it from ever "
   "listing something that is not on the page. Arrow keys and <kbd>Enter</kbd>, matches highlighted in "
   "their sentence."),
  ("Checked in a browser", "The built page is driven headless at three widths — console errors, the "
   "search box's keyboard behaviour, result ranking and horizontal overflow. That is what found "
   "issue&nbsp;183, which had been in the page since it was written."),
 ]),
]

# Counted, not typed. These three numbers were hand-written and went stale on almost
# every change — the suite then failed on the *number* rather than on the code, which
# teaches people to ignore a red test. `tools/testcount.py` reads the suite the way pytest
# selects it.
_COUNTS = _test_counts()

TESTS = [
 ("unit", _COUNTS["unit"], "no network, no config, no vCenter", "the default run"),
 ("live read-only", _COUNTS["live read-only"], "a lab named in <code>tests/lab.toml</code>", "1.2 s"),
 ("live end-to-end", _COUNTS["live end-to-end"], "+ <code>--live-e2e</code>",
  "creates and destroys only <code>zcli-vsphere-test-*</code>"),
]

GUARDS = [
 ("One list of targets", "<code>tests/lab.toml</code> describes the two nested labs the suite may touch — "
  "host, credentials, cluster, datastore, network, template — and <code>ZCLI_VSPHERE_TEST_ENV</code> must "
  "name one of them. A registered environment the file does not describe is not a test target, and no flag "
  "adds one."),
 ("Run-scoped prefix", "Everything created is <code>zcli-vsphere-test-&lt;runid&gt;-*</code>, and "
  "<code>assert_ours()</code> runs immediately before any destroy. A test reaching for something it did not "
  "create fails instead of proceeding — and this is what made the orphans from issue&nbsp;9 findable."),
 ("Teardown always runs", "A session finalizer plus <code>atexit</code>. Honest limitation: neither survives "
  "SIGKILL, so <code>sweep_stale()</code> exists for what a killed run leaves behind."),
 ("Mutating gated separately", "Enforced in <code>pytest_collection_modifyitems</code> — see issue&nbsp;9 for "
  "why a fixture was not enough."),
]
