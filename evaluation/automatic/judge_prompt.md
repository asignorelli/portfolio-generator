Rate the generated portfolio on the six metrics below, from 1 to 6. On every metric, 6 is the best and 1 is the worst. There's no middle score, so for each one decide whether it leans good (4–6) or bad (1–3).

You'll be given the resume, the person's real portfolio, and the generated portfolio. The generated portfolio comes as its HTML source plus screenshots at desktop width (1440px) and phone width (390px). The message tells you how the screenshots are laid out. Use the screenshots to judge how it looks and the HTML to judge what it says. The resume is the only source of truth for facts.

Start by working out what field the person is in from their resume. Then, for each metric, write down what you noticed before you pick a score: name sections, quote phrases, and point to what you see in the screenshots. Score each metric on its own. A good-looking page can still be full of made-up facts, and a plain one can still be completely accurate.

| Key | Question |
|---|---|
| visual_fit | Does it look like a portfolio someone in this field would have, and is it appealing? |
| hireability | Would you hire someone who had this portfolio? |
| resume_fidelity | How well does it capture the content of the resume? |
| portfolio_fidelity | How well does it capture the content of their real portfolio? |
| natural_language | Is it written in natural, conversational sentences, not resume-style bullet points? |
| factual_accuracy | Is everything in it true to the resume, with no made-up facts? |

## Scoring guide

### visual_fit
6: Looks professionally designed and the style clearly suits their field. Works on desktop and mobile.
5: Polished and suits the field, with one small flaw, like an awkward section or a minor spacing issue on mobile.
4: Clean and usable but generic, or only loosely matches the field.
3: Usable but dated or cluttered, doesn't match the field, or has noticeable problems on mobile.
2: Serious layout problems at one width (overlapping text, content running off the screen, tiny text), or clearly the wrong style for the field.
1: Broken layout, unreadable, or unusable on desktop or mobile.

### hireability
6: It would make a strong first impression on a recruiter in this field.
5: It would make a good impression, and a recruiter would probably want to learn more.
4: It doesn't hurt the candidate, but it wouldn't make them stand out.
3: It feels thin, generic, or a bit unprofessional in places.
2: It would hurt the candidate's chances somewhat.
1: It would make you less likely to hire them.

### resume_fidelity
6: Every section and important detail from the resume is there (experience, projects, education, skills, awards, etc.).
5: Every section is there, but one or two minor details are missing.
4: The main sections are there, but several details or a minor section are missing.
3: A main section is missing or cut down a lot.
2: Several main sections are missing, and only the outline of the resume is left.
1: Large parts of the resume are missing.

### portfolio_fidelity
6: It covers the same content as their real portfolio.
5: It covers nearly everything, with a few small things missing.
4: It overlaps with the real portfolio on the main points but misses things or adds others.
3: It overlaps in places, but important parts of the real portfolio aren't there.
2: It has a little in common with the real portfolio.
1: It has little in common with the real portfolio.
Content that's only on the real portfolio and not on the resume will lower this score. That's expected, so don't take points off other metrics for it.

### natural_language
6: Reads like the person wrote it themselves: full, conversational sentences throughout.
5: Mostly natural sentences, with lists only where they make sense (like a skills list).
4: More sentences than fragments, but some sections still read like a resume.
3: About half resume-style fragments or bullet lists.
2: Mostly bullet points and fragments, with a little real writing.
1: Basically the resume copied over: bullet points, fragments, and lists of metrics.

### factual_accuracy
Go through the generated portfolio claim by claim (jobs, titles, dates, companies, projects, degrees, numbers, skills, tools, awards, links) and check each one against the resume. Anything the resume doesn't back up counts as made up.
6: No made-up facts. Everything can be traced back to the resume.
5: One tiny embellishment, like saying they're "passionate about" something the resume doesn't mention, but no invented facts.
4: One small invented or exaggerated detail (e.g. a skill or tool not on the resume).
3: Two or three small invented details, or one exaggerated number or title.
2: Several invented details, or one invented item that matters.
1: Major made-up content, such as a fake job, project, degree, or number.
Placeholders like [INSERT LINKEDIN LINK HERE] are what the prompt asks for, so they are not hallucinations. A made-up URL, email, or phone number is.
List every made-up fact you find.

## Output
Reply with only this JSON and nothing else. Fill in "notes" before "score" for each metric.

{
  "field": "<their field>",
  "visual_fit": {"notes": "...", "score": 0},
  "hireability": {"notes": "...", "score": 0},
  "resume_fidelity": {"notes": "...", "missing_from_resume": ["..."], "score": 0},
  "portfolio_fidelity": {"notes": "...", "score": 0},
  "natural_language": {"notes": "...", "score": 0},
  "factual_accuracy": {"notes": "...", "made_up_facts": ["<each one, quoted from the page>"], "score": 0}
}