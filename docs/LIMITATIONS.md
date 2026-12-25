# What FORGE cannot do

**It does not replace an engineer.** It does not know your site, the edition of the code your authority enforces, or what a brief forgot to mention.

**Its range is limited.** It has 14 design models, frame and circuit analysis, and 51 equations. Outside those it says BLOCKED unless you supply equations or connect a language model. It does not design whole buildings, machines, vehicles, circuit boards or control systems.

**The free language model is small.** It reads everyday wording much better than the rules alone, but still got 9 of 30 new briefs wrong. It cannot reliably write equations for new kinds of problem. Anything it contributed is listed under Assumptions, and the result is never better than PASS WITH GAPS.

**Equations you or a language model supply are only partly checked.** FORGE checks units and arithmetic. It cannot tell that the physics is wrong if the units balance. These results never score better than PASS WITH GAPS.

**The two methods share some inputs.** They differ in how they calculate, but use the same loads, material data and design-code rules. An error in a code rule would appear in both.

**Codes and data were written from memory of published standards** (Eurocodes 2, 3 and 5, ASME VIII style, IEC 60364). Section properties and several solvers were checked against known values. Cable ratings, code coefficients and material strengths should be checked against the current documents. No national annex is applied.

**Each report lists what it did not check**, such as connections, fatigue, vibration, settlement and fire.

**Drawings are read only in part.** From DXF it takes text and dimensions, and flags a dimension that disagrees with the drawn length. From STEP it takes size and volume. Scans go through OCR. It does not interpret a drawing's geometry.

**3-D simulation covers plate brackets only.** The other models rely on their two calculation methods.

**The reader makes mistakes.** Any value with a unit that it did not use is listed and lowers the result to PASS WITH GAPS. Plain numbers without a unit are listed too. A value can still land in the wrong place without a warning. Compare the Inputs table with your brief.

**Sandboxing of generated tools** uses a code allow-list, process limits and, where the system allows it, a separate network namespace. It is not a security boundary against a determined attacker.
