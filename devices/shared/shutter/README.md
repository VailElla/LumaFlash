# Camera input

Run `python devices/shared/shutter/rebuild.py` to compare emitted Thumb code with the installed module. The iT32 host panels also compile the fixed-shoe rendezvous. Rebuild both controls modules after changing it. Regenerating a module uses `--write`. Each site is checked against the selected input image during composition.

## Digital

A validated B6 starts a preparation on the fixed-shoe touch flashes. The initial shot code may be visible before all group parameters have been sent. The final parser return publishes the round after the normal B4 and any HSS setup. An interrupt in the intervening window records one falling edge. The code restores the previous interrupt mask before calling the original transmitter. It never waits for a second edge or delays the radio to approximate a shutter speed.

On Gr touch builds a validated B6 also checks for unsent changes after LOW or OD was switched off. The first Thumb function of each complete Gr overlay is a fixed entry for this check. Both link recipes enforce its address. Compact, strip-only and Multi paths do not call it. The edge latch is active before transmission. The foreground task still owns ordinary edits.

X3 and X3 Pro have an upstream shoe controller. Their main CPU starts tracking at the first B6 or BA byte. A marker from the completed preparation is required even when an edge arrived earlier. B4 preflash, discarded checksums and half-press cancellation cannot publish the pending measurement. A radio driver can repeat one request on the air. Count logical dispatches separately from FIFO writes.

In ALL, both the early setup and main preparation send the current groups. A different controller may have changed the receivers between the two calls. The main dispatcher also compares each effective row again at release, including simultaneous preset changes. X3 stores the comparison table at `0x2005FF00..0x2005FF2B` after the LED sequencer. X3 Pro uses `0x201831B8..0x201831FB` between the dispatcher and scene state. Multi compares the common power, count, frequency and mask instead.

## Manual center contact

Use normal sync and manual output. On V100 turn All-Shoot off first, then select Center pin in Settings. On V480 and V1 mid N the same row selects ONE. iT30 Pro uses PIN on the native carousel or the contact tile on the Gr panel. Return to OFF for digital operation. A conflicting TTL group, Multi, HSS, prearm, busy indication or missing ready state inhibits the contact. A menu event never calls a firing routine.

The input override runs at the native analogue/digital fork and leaves the detected shoe type intact. The original pulse qualification, local head settings and D5 09 path remain in use. Distinct manual edges within 10 ms are treated as bounce. The timer is a free-running millisecond counter. No delay is inserted before the edge. The Gr and native iT30 Pro layouts share the validated preference field. RC9 stores the manual input in the redundant upper bits of the mode byte. The other touch flashes retain the step bit and a checked two-bit tag in the last settings byte.

A dedicated adapter can still present two falling edges. In manual center mode, a valid B1/B2 opens a metering interval. Ignore every edge in it, including repeats more than 10 ms apart. A valid B6 (also BA on X3), B7 cancellation or more than 250 ms without renewal ends the interval. This uses the existing camera preparation horizon. It adds no wait to an ordinary contact. The 10 ms debounce timestamp survives intervening camera packets. On the smaller controllers with a decoded shot byte, reject the metering code (low nibble 8) at the shoe input. The native camera decoder owns that byte.

An EXTI interrupt may preempt the checksum handler. Once the parser has buffered the opcode, suppress edges during B1, B2 and B7. Hold one edge during B6 (or X3 BA) until checksum acceptance, then recheck the manual input and debounce conditions. A failed checksum, cancellation, input change or expired edge cannot supply a later shot. Debounce is checked at the edge as well as at release. An edge 9 ms after a shot cannot become eligible when the checksum completes at 10 ms. After debounce the touch controller reuses the full 32-bit release tick for the pending edge. A delayed checksum at 65,536 ms cannot revive it. If the packet stops, the first intercepted edge sets a deadline. Repeats do not extend it. A fresh edge after 250 ms resets the incomplete parser and can trigger an ordinary manual exposure. The dock rechecks the D2 handshake and shares the 10 ms bounce guard. Ordinary passive contacts still dispatch immediately.

With no digital command or decoded state, two separate closures on a passive shoe are indistinguishable from two exposures. Check the camera's manual flash setting in this case. The guard does not infer intent from the time between shots.

Changing the input clears the local TCM tag. A pending digital release cannot cross the menu switch or even an inhibited center contact. A preloaded high-speed strobe is retired by the existing expiry routine. The iT30 Pro Gr menu also blocks changes during a shot. Confirm the next fresh digital preparation separately.

Use `verify_sync.py`, `verify_compact_sync.py`, `verify_trigger_sync.py`, `verify_it32_sync.py` and `verify_touch_contact.py` under keypatch with local images. Tests distinguish the head entry, computed duration, radio request and receiver dispatch. They cannot measure light, hot shoe electrical characteristics or the camera's shutter window.

### Replaying the two edges

On a local tree with the pinned images, run `python keypatch/verify_touch_contact.py --model it30pros`. This executes the camera parser, EXTI10, native manual calculation and PA1 writes in both layouts. For each camera and TX role, the metering edge and its repeat must produce no head gate or RF release. After B6 the next accepted edge must produce one PA1 set/reset pair. Only TX sends D5 09. The replay also interrupts the checksum handler, resumes the interrupted stack and checks for unexpected output before validation. Also check the digital path, including its intended preflash, with `python keypatch/verify_sync.py --model it30pros`.

Run the following scripts under `keypatch/` without model arguments for the remaining manual input checks.

| Input | Replay |
| --- | --- |
| iT30 Pro, V100, V480, V1 mid N | `verify_touch_contact.py` |
| X3 and X3 Pro | `verify_trigger_contact.py` |
| Docked and detached X5 | `verify_it32_sync.py`, `verify_x5_chain.py`, `verify_x5_center.py` |
| X2T, XPro and XPro II | `verify_key_contact.py` |
| X1T | `verify_segment_contact.py`, `verify_segment_avr.py` |
| 350, V1, V1 Pro and V860 III | `verify_segment_shoe.py`, `verify_speedlite_contact.py` |
| G1 and V860 II N G3 | `verify_avr_shoe.py`, `verify_g3_shoe.py` |

The last four rows inject the decoded metering state before the physical input interrupt. They do not establish which camera and adapter combinations actually present that state or how long the camera holds it.

## X3 family

The existing Legacy Hot Shoe setting selects manual output. Selecting it clears Multi, APP, broadcast shooting and HSS. The Pro selector uses the same stored manual group levels as the smaller controller. No TTL measurement is converted by changing the input. Unavailable or inactive groups remain subject to the normal outgoing power and enable checks. The selector accepts changes to other fields. An incomplete digital exposure is retired when switching inputs.

Run `verify_trigger_contact.py` for the two UI implementations, native settings write and boot, IRQ, stored levels, disabled group and digital recovery. A single accepted contact sends two native D5 09 copies. The 10 ms switch debounce only rejects another input edge. It does not wait, alter the spacing between the two packets or require that the receiver hear the first copy.

## Camera-only local head

The same B6 rendezvous covers role 0 and the wireless master. It remembers which role owned the preparation. In camera-only mode the radio ID and channel have no effect. On C and N the native foreground routine can be preempted before the normal pulse width becomes current. Run that calculation after the final camera byte, before accepting the edge. HSS and the other mounts retain their head calculations in the original dispatcher.

The local TTL slot occupies offsets 12 through 14 of the volatile shutter area. Offset 15 remains available to the V100 receive filter. The slot is committed after the native main, when the stored compensation, clock and mode are valid. The local mode button still selects M when there is no history, leaving the previous manual level intact. Only an applicable history can enter the native conversion and limiting path. A half-press or preflash can update the working register without changing this slot. The X5 tag distinguishes the mount and the two C variants. Factory reset retires pending shutter preparation and the local TCM sample. V100, iT30 Pro and the iT32 docked host use the same emitter with their native state addresses. The dock also clears its selected-mount byte, while fixed shoes preserve the native decoder byte where present. V480 and V1 mid use the existing full compact panel reset, which also covers their adjacent scene state. Replay both layouts on pinned images with `keypatch/verify_optical_settings.py` and `keypatch/verify_it_factory_reset.py`.

Run `python keypatch/verify_local_shutter.py` with the image inputs. It covers both Gr and native layouts, all seven X5 slots per host, cancelled and late input, timer wrap, missing readiness, repeated contacts, F sync deactivation and changing compensation. The local head register, pulse command and emitted light have different meanings. These checks do not measure optical output.

## Multi

On X3, Multi uses one bit per active A–E group. The camera receiver accepts either a broadcast B4=2 or a complete set of addressed B4=2 packets for exactly that nonempty mask. Normal, linear and Multi paths share the end-of-parser check. Selecting a different Multi bank discards the old edge. Verify the native receiver timer and GPIO with verify_x3_multi.py and verify_multi.py.

In the V100 Multi bank, All-Shoot invalidates the mode acknowledgement after BF so the native queue refreshes all sixteen levels before B4. The C and N camera count limit in byte 11 of the fixed-mount shutter state applies to this round only. The menu count survives the shot. Run verify_touch_multi.py for the native and Gr panels and verify_dock_multi.py for the seven X5 slots in each host.

## Rear curtain

Only the linear BA samples identify the rear curtain separately. Match
E0 bit 2 with E1 2D and a non-HSS B3. B4 and the end of preparation
must arrive normally. A delayed digital edge can then commit the
applicable samples once. A missing edge, B7 or an incomplete new shot
leaves the last successful history in place. B6 retains the normal
age check. Run verify_rear.py with the matching shoe and body inputs.

The clock for XPro II ordinary release is independent of TCM expiry.
`verify_key_sync.py` compares the first IRQ with the original image and
checks a second IRQ on the patched image. It crosses the 32-bit wrap at
250, 251, 800 and 30,000 ticks. A stale reading cannot refresh history.
A 2A state alone does not grant release on a mount whose original IRQ
rejects it.

### Decoded inputs and their limits

Addresses below are Thumb addresses in the registered inputs. The X3
addresses belong to the embedded shoe MCU, mapped at 0x08002000.
`verify_rear.py` supplies decoded state to the shoe routine. It does
not emulate a camera's proprietary bus.

| Shoe | Calls to the standard B6 routine | Normal / high-speed selector sites |
| --- | --- | --- |
| X3 S | 08004EA0, 08004EA8 | 08004E86, 08004E94 |
| X3 Pro S | 08004ECA, 08004ED2 | 08004EB0, 08004EBE |
| X3 O | 080026C8, 08004C94, 08004C9C | 080026B0–26C8, 08004C74–4C92 |
| X3 Pro O | 08002740, 08004D10, 08004D18 | 08002728–2740, 08004CF0–4D0E |

These call sites select 0A or 1A. They do not establish a camera source
for 2A. At the converter load (S 08002200, O 0800213E, Pro O 080021B2),
the ordinary lookup now accepts a decoded 2A in its working register.
This preserves the raw reading, FEC and BA selector. A real zero reading
must not be overwritten. Builds preserving the original shoe leave that
image untouched.

On fixed O, the V480 and iT30 Pro B6 routines load 0A at 08018F62 and
0801D110 and store it two bytes later. V100 O at 08018D1A–08018D56
tests for 1 and selects only 0A/1A and E1 3D/25. The V100 F counterpart
is at 08019852–0801988E. No independent rear bit follows from those
ordinary inputs. The O regression replaces the decoded store before
the parser finishes, then runs the real IRQ. Only a normal B6 without
Multi or a high-speed preload is eligible. This probe does not claim a
camera emits that state. See `verify_sync.py` and `verify_compact_sync.py`.
