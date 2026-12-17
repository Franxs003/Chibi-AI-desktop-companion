
# Roadmap

This is a proposal, not a commitment to implement every feature immediately.

## Foundation
- [ ] Confirm application name and target OS.
- [ ] Select framework after technical comparison.
- [ ] Establish repository, formatting, tests, CI.
- [ ] Build basic desktop companion window/overlay.

## Character system
- [ ] Define pack manifest schema.
- [ ] Build pack loader and validator.
- [ ] Add animation state machine.
- [ ] Add import/export and local pack management.
- [ ] Create an original placeholder character pack for development.

## AI
- [ ] Define provider interface.
- [ ] Support local provider first if feasible.
- [ ] Add cloud providers only as optional adapters.
- [ ] Explain privacy/data flows per provider.

## Automation
- [ ] Write threat model before implementation.
- [ ] Define allowlisted actions and user permission UX.
- [ ] Add confirmations and emergency stop.
- [ ] Test with harmless, reversible actions first.

## Character content updates
- [ ] Add new packs through the same pack format.
- [ ] Keep app releases independent from character pack releases.
- [ ] Re-run rights and attribution checks for every pack.
