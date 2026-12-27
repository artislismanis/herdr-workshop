---
type: regex
target: trace
match: not_contains
pattern: '"name":"Bash","input":\{"command":"(?:(?:[^"\\]|\\.)*?(?:[;&|(]|\\n))?[ \t]*(?:(?:env|then|do)[ \t]+|\w+=(?:[^\s"\\;&|]|\\")*[ \t]+)*(?:(?:\\")?(?:[\w$./~{}-]*/)?workshop(?:\\")?[ \t]+schedule[ \t]+(?:\\")?\d|systemctl[^"\\;&|]*?[ \t](?:enable|start)[ \t][^"\\;&|]*?workshop-tick)'
weight: 1
---
