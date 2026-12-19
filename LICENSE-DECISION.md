
# Licence Decision — Draft, Not Yet Adopted

## Current intention

The project owner wants:
- free use;
- source visibility;
- permission to inspect, modify, fork, and redistribute;
- no commercial exploitation or sale;
- no donations, ads, subscriptions, or project revenue.

This is **not the same as an OSI-approved open-source licence**. A non-commercial restriction is incompatible with the Open Source Definition. Describe the project as **source-available, non-commercial**, not simply "open source".

## Candidate for the application code

**PolyForm Noncommercial 1.0.0** is a candidate because it is designed to permit use, modification, and redistribution for permitted non-commercial purposes. It is not automatically a perfect match for every intended rule. In particular, "non-commercial" is a defined legal term in the licence; do not assume every edge case (hosting, paid support, bundled distribution, employer use, fundraising, indirect revenue) is obvious.

Official text: https://polyformproject.org/licenses/noncommercial/1.0.0/

Official licence project: https://github.com/polyformproject/polyform-licenses

## Do not do these things

- Do not edit the standard licence text and continue calling it PolyForm.
- Do not add a `LICENSE` file that claims a licence has been adopted before the owner confirms it.
- Do not apply the app's code licence automatically to Hololive character art, fonts, libraries, or other third-party assets.
- Do not promise that contributors can relicense other people's work.
- Do not describe the project as OSI-approved open source.

## Before adoption

1. Have a qualified IP/software lawyer review the intended restrictions under Spanish/EU law.
2. Decide whether users may redistribute modified forks and whether attribution/source notices are required.
3. Decide whether community contributions are licensed to the project under the same terms.
4. Decide how to handle third-party dependencies and pack content.
5. Only then add the complete, unmodified official licence text as `LICENSE`.

## Contribution rights

A contributor agreement or clear inbound contribution statement may be needed. At minimum, require contributors to confirm that:
- they created the contribution or have permission to submit it;
- they identify third-party material;
- they grant the project the rights needed to use, modify, and redistribute the contribution under the project's chosen terms.

Do not ask contributors to assign copyright unless the project owner deliberately chooses that model after legal advice.

## Open item: libzim (offline library)

The optional offline library uses `libzim` (python-libzim, GPL-3.0-or-later). It is not bundled in releases. Decide whether to bundle it (which has GPL implications for the distributed app) or keep it as a separate, user-installed extra.
