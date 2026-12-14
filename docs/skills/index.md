(skills)=
# Skills

This section contains skills that you can feed into your LLM of choice to perform a task.

Note that the skills provided here have not been extensively battle-tested or refined so your mileage may vary.


```{toctree}
:maxdepth: 2

sphinx-stack-3-upgrade
```


## To create a skill

When discussing with an LLM, keep track of the decisions and actions in a .md file.
Once you are happy with the output of your session, prompt the LLM to turn it into a skill.
For example:

> Turn the session recorded in `<log.md>` into a reusable skill named `<name>`: keep the steps that worked, what went wrong and the corrections, and leave out repo-specific values; show me a file plan for approval before writing anything.

You can also use [a skill to generate skills](https://github.com/canonical/copilot-collections/tree/main/skills/generate-agent-skills).
See {ref}`Meta approaches<meta-approaches>` for more details.