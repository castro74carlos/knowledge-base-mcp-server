# Issue planning workflow

Start by checking the open issues and pull requests, reviewing repository guidance, and identifying prerequisites. Use an independent branch from current main for each issue whose prerequisites have merged.

If agent capacity prevents running all four roles, the lead covers the missing role and records the substitution.

## Round 1

1. The planner inspects the issue and proposes implementation, regression coverage, and validation.
2. The critic challenges the proposal against the repository and identifies concrete gaps.
3. The defender answers the objections with evidence and calls out the parts of the plan worth keeping.
4. The verdict agent records a provisional decision and the questions that round 2 must resolve.

## Round 2

1. The planner revises the plan using the round 1 feedback.
2. The critic checks the revision against the outstanding objections.
3. The defender checks remaining tradeoffs and confirms how to verify the behavior.
4. The verdict agent selects the implementation and acceptance checks.

## Implementation and review

Implement the accepted plan, run the repository's checks, and have a reviewer inspect the resulting diff for correctness and regressions. Address actionable findings and rerun affected checks. Push the branch and open a PR that links the issue and reports validation. Check that the PR is open and based on the intended branch.
