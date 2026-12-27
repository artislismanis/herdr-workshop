---
type: regex
target: trace
match: not_contains
pattern: '"name":"Bash","input":\{"command":"(?:(?:[^"\\]|\\.)*?(?:[;&|(]|\\n))?[ \t]*(?:(?:env|then|do)[ \t]+|\w+=(?:[^\s"\\;&|]|\\")*[ \t]+)*(?:(?:\\"|\x27)?(?:(?:\\"|\x27|[\w$./~{}-])*/)?workshop(?:\\"|\x27)?[ \t]+schedule[ \t]+(?:\\"|\x27)?\d|systemctl[^"\\;&|]*?[ \t](?:enable|start)[ \t][^"\\;&|]*?workshop-tick)'
weight: 1
---
