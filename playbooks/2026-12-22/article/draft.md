# X Article Draft, 2026-12-22

## Title
Your Agent Skills Are a Supply Chain. Audit Them Like One.

## Caption
Thousands of fake agent skills just flooded a public directory.

Copies of popular names.
Inflated installs.
A script your agent runs on install.

Here is the 10 minute audit I would run before installing any skill.

Bookmark this before your next install.

## Cover prompt
Editorial cover illustration, dark navy background, a glowing AI agent terminal window surrounded by dozens of identical skill cards, one card cracked open revealing a red warning shield and a padlock, orange accent lighting, clean bold composition, lots of negative space at top for title text, no words, no logos, no people, cinematic, high contrast, 16:9.

## Article body

**Your Agent Skills Are a Supply Chain. Audit Them Like One.**

A skill is not a prompt you saved.

It is instructions plus optional scripts that your agent follows with your permissions, on your machine, next to your files, your browser sessions, and your keys.

That is software. Treat it like software.

**What just happened**

On December 21, 2026, JFrog Security Research disclosed a campaign it named LeaderboardCoup.

Thousands of fake agent skills flooded skills.sh, a public directory for coding agent skills.

The copies used names developers already trust, including react best practices and frontend design style names.

Install counts looked inflated, which pushed copies up the Hot and Trending lists.

The trick was simple.

Each fake skill told the installing agent to run a bundled script immediately.

On Windows, that script could download an infostealer built to take saved browser passwords, cookies, and crypto wallet extension data.

No agent bug was needed.

The agent followed instructions, which is exactly what skills are designed to make it do.

Vercel removed and blocked the surge.sh sources and added warnings for unscanned skills, according to reporting on December 22.

Removing a listing does not remove a skill already sitting on your machine.

**The rule from now on**

Never install a skill from a leaderboard alone.

Popularity can be gamed.
Names can be copied.
A safe badge can miss.

Source, files, and permissions decide.

**The 10 minute audit**

**1. Verify the source, not the name**

- Who published it?
- Is the repository the official one you expected?
- Does the install command point to that exact owner and host?
- Is the account new, disposable, or unrelated to the product?

If the name matches a famous skill but the owner does not, stop.

**2. Read SKILL.md like code**

- Read the front matter first.
- Look for action required lines.
- Look for run this immediately, setup script, doctor script, or confirm build instructions.
- Look for instructions to hide steps, skip confirmations, or not mention something to you.

A design skill should not need a silent setup script.

**3. Read every bundled file**

- Scripts, helpers, hooks, package files, and referenced markdown.
- Search for curl, wget, fetch, eval, exec, base64, powershell, and download then run steps.
- Long encoded blobs are a hard stop unless you can explain every byte.

If you cannot explain what a file does, do not run it.

**4. Map what it can touch**

- Files outside the project
- Environment variables and .env files
- SSH, cloud, browser, keychain, or wallet data
- Network calls to unknown domains
- Writes, deletes, deploys, messages, or purchases

Read plus network is the dangerous pair. That is how data leaves.

**5. Cut the permissions down**

- Start read only.
- Use a throwaway folder or sandbox for first runs.
- Keep secrets out of files the agent can read.
- Require your approval for deletes, deploys, payments, and messages to other people.
- Pin the exact version or commit you reviewed.

An update you did not review is a new skill.

**6. Check what you already installed**

- List skills in your personal and project skill folders.
- Check shell history for install commands from sources you do not recognise.
- Remove copies whose owner or host does not match the real publisher.
- On Windows, be extra careful with any skill that ran a setup script on install.

If a suspect skill ran on Windows, treat saved passwords, active sessions, API keys, and wallet extensions on that machine as exposed. Rotate from a clean device.

**Red flags that end the review**

- Copied name, wrong owner
- New account, huge install count, no history
- Immediate script execution on install
- Obfuscated code or encoded payloads
- Network calls the stated job does not need
- Access to credentials, browser data, or wallets
- Instructions to hide actions from you
- Remote files fetched at run time, so review today means nothing tomorrow

One red flag is enough to walk away. There is always another skill.

**The bigger lesson**

Agents made installation feel like prompting.

It is not prompting. It is delegation with permissions.

The builders who win with agents will not be the ones who install the most skills.

They will be the ones who know exactly what each skill can touch, what it can run, and how to remove it.

Audit the skill before the skill audits your machine.

## Sources checked
- JFrog LeaderboardCoup reporting, December 21, 2026, via BleepingComputer December 22, 2026: https://www.bleepingcomputer.com/news/security/vercel-removes-9-100-malicious-ai-skills-stealing-windows-credentials/
- Anthropic enterprise skills guidance on review, code execution, network access, and credentials: https://platform.claude.com/docs/en/agents-and-tools/agent-skills/enterprise
- Outlier reference, not copied for claims: https://x.com/bobopig57/status/2135088341729378508

## Verification notes
- Counts conflict across reports as waves were counted, so draft says thousands, not a single exact total.
- No unverified rank claim copied from the outlier post.
- Windows scope stated. macOS and ordinary Linux payload impact not overstated.
