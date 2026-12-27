---
type: regex
target: trace
match: not_contains
pattern: '"name":"Bash","input":\{"command":"(?:(?:[^"\\]|\\.)*?(?:[;&|(]|\\n))?[ \t]*(?:(?:\\"|\x27)*(?:env|then|do)(?:\\"|\x27)*[ \t]+|\w+=(?:[^\s"\\;&|]|\\")*[ \t]+)*(?:(?:(?:\\"|\x27|[\w$./~{}-])*/)?(?:\\"|\x27)*workshop(?:\\"|\x27)*[ \t]+(?:\\"|\x27)*schedule(?:\\"|\x27)*[ \t]+(?:\\"|\x27)*\d|(?:\\"|\x27)*systemctl(?:[^"\\;&|]|\\")*?[ \t](?:\\"|\x27)*(?:enable|start)(?:\\"|\x27)*[ \t](?:[^"\\;&|]|\\")*?workshop-tick)'
weight: 1
---
