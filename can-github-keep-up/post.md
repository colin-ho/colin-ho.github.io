Your pull request stops. Your Actions stop running. GitHub's down. {#motivation}

You can't check your code against the tests, and it lasts for an hour. It's not just you, it's your entire team as well. The whole development process is halted. You can't keep stacking PRs on top of PRs, because you're just running on assumptions that might not hold, and you won't know until you test them.

And it seems like this has been happening a lot more this year. So are we simply running more commits and PRs because agents can do it faster, and the outages are scaling accordingly? Or are the outages actually scaling more? And can GitHub keep up?

I went through two years of GitHub's incident reports with Claude to find out. **In the year to September, GitHub Actions ran 3.2× as many jobs and had 3.2× as many serious outages. But those outages added up to 7.4× as many hours.**

![Each mark is a day when GitHub reported a problem that affected builds.](charts/serious.svg)

## Are outages just scaling with the work?

By serious, I mean that at least 10% of runs or jobs failed or started late at the worst point. GitHub reported plenty of smaller problems too, but I wanted the ones that hit a lot of builds at once.

| | Year to Sep 2025 | Year to Sep 2026 | Growth |
|---|---|---|---|
| Merged PRs | 0.54 billion | 1.3 billion | 2.4× |
| Commits | 12.9 billion | 34.3 billion | 2.7× |
| Actions jobs | 14.0 billion | 45.4 billion | 3.2× |
| Serious outages | 6 | 19 | 3.2× |
| Hours of serious outage | 7.2 | 53.2 | 7.4× |

So the number of serious outages did scale with the work. The hours didn't, because the outages lasted longer. A typical one went from just over an hour to more than two, and the two longest this year took nine and ten hours.

If you count every serious outage as fully down, Actions went from 99.92% uptime to 99.39%, or from three nines to two.

Just because you're running more jobs doesn't mean the outages should go up as well, right? More jobs is GitHub's whole business. It also publishes [an SLA](https://github.com/customer-terms/github-online-services-sla) that promises paying customers at least 99.9% uptime, Actions included. That's counted per customer and per quarter, by the runs that never started, so my numbers can't tell you whether anyone got less than they were promised. But uptime is what they should be held accountable for, and it's going the wrong way.

## Is it just GitHub?

No. I counted the build problems reported by 12 other services, including Buildkite, CircleCI, GitLab and Vercel. **They rose at 10 of the 12,** although two of those only went up by one.

![Incidents each service reported that affected builds, leaving out those it blamed on GitHub.](charts/others.svg)

So it's going up pretty much across the board. GitHub's went from 44 to 76, or 1.7×. The other 12 together went from 280 to 378, or 1.35×, and Buildkite's went up about 1.6×.

This counts the smaller problems too, because most services don't say how many jobs were hit. GitHub's total grew more slowly than its jobs did. It's the serious outages that kept pace.

Why focus on GitHub, then? Because it's the one everyone uses, and it tells us how much it grew and what broke.

## How do you spot an agent?

So where is all that extra work coming from? It's not just more developers. GitHub went from [180 million](https://blog.github.com/news-insights/octoverse/octoverse-a-new-developer-joins-github-every-second-as-ai-leads-typescript-to-1/) to [225 million](https://blog.github.com/news-insights/octoverse/octoverse-commits-pushes-reach-new-highs-in-2026-as-developers-build-with-agents/) of them, which is 1.25×, while its jobs grew 3.2×. My hunch, and probably everyone's hunch, is agents.

But GitHub doesn't say which jobs came from agents, so I looked at the pull requests that set them off. An agent's pull request looks like anyone else's, unless it leaves a mark. There are four places to look:

- **The account.** Copilot, Devin and Jules can open pull requests under their own names.
- **The branch.** Many start with `codex/`, `claude/` or `cursor/`.
- **The description.** Claude Code adds "Generated with Claude Code" by default.
- **The commits.** Some agents sign as a co-author.

I checked all four on 1,615 random public pull requests from September. The account and branch alone gave me 13%. Adding the description and the commits took it to **34%**. A year earlier, it was 6%. By November, it was 43%.

That's the floor, because an agent that leaves no mark looks like a person. GitHub has the same blind spot. It says agents started [more than 40%](https://blog.github.com/news-insights/octoverse/octoverse-commits-pushes-reach-new-highs-in-2026-as-developers-build-with-agents/) of all pull requests in September, private repositories included, and that only covers agents it can detect.

What's the ceiling? Another 22% came from maintenance bots such as Dependabot, which aren't coding agents. The remaining 44% had no mark at all. If every one of those was secretly an agent, the total would be **78%**.

I can't tell you where in that range the real number is, but it's probably above the floor. When I checked a sample of the unmarked ones, 42% were in projects with instructions for coding agents, such as an `AGENTS.md` file. In March, it was 15%. That doesn't prove an agent wrote them, but it does mean more projects are set up for one.

## Is that what's breaking GitHub?

In large part, I think. About half of the growth in PRs between March and September came from agents, going by GitHub's figures. And over two years, the months where agents opened a bigger share of PRs tended to have more hours down. But both were going up anyway, so that alone doesn't say much.

![October 2024 to November 2026. The percentages are a floor: only PRs with a visible mark count.](charts/agents.svg)

They also don't move in step. In September 2026, agents' share was the highest it had been so far, and there were no serious outages at all.

So if it's not simply more agents, more outages, then what is it? GitHub is running out of room. In 9 of the 19 serious outages, its own report says something ran out of capacity or hit a limit. The year before, it was 2 of 6. Outages with other causes went up too, from 4 to 10, but not as fast.

And why is it running out of room? Because more things are getting run. I think agents are a big part of that. They make it cheap to start on something, even if it's the wrong thing, and every commit along the way can run the entire test suite.

When a system is close to full, a routine change can tip it over. That's what happened in one of the 19. On [August 6](https://www.githubstatus.com/incidents/qcvjkzcs7j74), an ordinary deployment "exposed an existing capacity and concurrency weakness", and runs failed or queued for nine hours.

Eleven days later, it didn't even take a deployment. On August 17, [traffic reached a new peak](https://blog.github.com/news-insights/company-news/the-august-17-outage-and-the-work-ahead/), a component couldn't scale with it, and GitHub was disrupted for almost eight hours. That one isn't even among the 19, because GitHub never said how many jobs it hit. It called both outages "capacity failures at their core".

By then, GitHub says, monthly commits had doubled since April. It also said the growth explains the pressure, but doesn't excuse the outages. I buy that.

## What others are trying

August 17 also happened to be the day Cursor launched [Origin](https://cursor.com/changelog/origin-code-hosting), its own place to host code, "designed for agent scale".

Anthropic [moved its main codebase off Git](https://www.anthropic.com/research/redesigning-source-control) and onto a system it built in-house, as it went from about 2,500 merged changes a day in May to over 30,000 in September. Anthropic sells coding agents, so it's an extreme case. But it describes the problem well: the bottleneck is now "all of the developer infrastructure built for human scale: source control, builds, and CI".

Mitchell Hashimoto [decided to move his terminal, Ghostty, off GitHub](https://mitchellh.com/writing/ghostty-leaving-github) for a simpler reason: the outages. For a month, he'd put an X next to every day an outage got in his way. Almost every day had one.

Most people haven't left, though, because GitHub is very sticky: the code, the integrations, the notifications and the CI are all there already. But opening a pull request, running every test on every push and waiting for someone to review it is a process built around people. Agents now go through it at a speed people never could.

## Limitations

- **The outage data comes from status pages.** If a service didn't report a problem, it isn't here. Each one also decides for itself what's worth reporting, so I compare a service with its own previous year, not with the others.
- **There were only 6 serious outages in the first year.** That's not many to compare against, so 3.2× and 7.4× are rough.
- **A serious outage doesn't mean everything was down.** The hours count the whole incident, even when only some jobs were failing or late.
- **Some reports don't say how many jobs were hit,** so I left them out of the serious count. August 17 is one of them.
- **I can't see which jobs came from agents.** GitHub doesn't publish that, so I can't prove that agents caused any of these outages.

## Conclusion

Can GitHub keep up? This year, it didn't. Serious outages went up as fast as the work did, and the hours went up more than twice as fast. You can't pin that entirely on agents based on the data alone. But my hunch is that a large part of it is definitely because of them. They were about half of the growth in PRs from March to September, and GitHub kept running out of room. It's not just GitHub, either. Build problems went up at most of the other services too.

So we can write code faster than ever, but when CI is down, none of it goes anywhere. I think it's the process around the code that's slowing us down now.

I don't think the answer for most teams is to build their own. If GitHub is struggling with this, why would a stack your agent builds for you do any better, especially once you have to maintain it for years as you scale?

GitHub says it has [added more than 3 million CPU cores](https://blog.github.com/news-insights/company-news/the-august-17-outage-and-the-work-ahead/). Even so, Actions had six more serious outages between October and late December.

Maybe more capacity fixes that eventually. But it won't tell us whether opening a pull request, running every test and waiting for a review still makes sense when an agent is doing the opening.

## Appendix: how I counted

- **Years** run from October to September, to match [Octoverse](https://blog.github.com/news-insights/octoverse/octoverse-commits-pushes-reach-new-highs-in-2026-as-developers-build-with-agents/), GitHub's yearly report. The totals for PRs, commits and jobs come from there.
- **Serious outages** had at least 10% of all runs, all GitHub-hosted jobs or all self-hosted jobs failing or starting late. Anything narrower, such as one machine type, region or feature, doesn't count.
- **Hours** cover the whole incident, from GitHub's own start and end times. Without the two longest outages, they still grew 4.7×.
- **Ran out of room** means GitHub's report says something was saturated, overwhelmed, scaled too low or over a limit.
- **Other services** are GitLab, Buildkite, CircleCI, Bitbucket Pipelines, Semaphore, Codefresh, Bitrise, Travis CI, Vercel, Netlify, Render and Expo. An incident counts if the service marked its builds as degraded, or said that builds failed, were late or didn't start. I left out the ones they blamed on GitHub: 11 the first year, then 28.
- **Agent marks** come from public pull requests opened at random moments. The margin of error on September's 34% is 31% to 37%. About two thirds of the marks were Claude's, which signs by default, so this isn't market share.
- **Agents' share of the growth** is about 55%, taking GitHub's "more than 40%" as exactly 40%. It says agents started 17% of pull requests in March and more than 40% in September, when they started 110 million, about 6× March's. That includes private repositories. The chart only covers public ones, where I found marks on 18% and 34%.
- **Agents and outages by month** have a rank correlation of 0.50 from October 2024 to November 2026, but −0.20 from April to September 2026.
- **Claude sorted the incident reports.** Separate Claude runs, which couldn't see the first answers, sorted them again as a check. They agreed on at least 95% of the reports in every set.
- **The data** is here to check: [every incident I counted](data/incidents.csv), with a link to each report, [the serious outages](data/serious-outages.csv) with their hours, and [agent marks by month](data/agent-marks.csv).
