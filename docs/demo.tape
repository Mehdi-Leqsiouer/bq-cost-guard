# Regenerate with: DEMO_PROJECT=<your-gcp-project> vhs docs/demo.tape
Output docs/demo.gif
Set Shell "bash"
Set FontSize 16
Set Width 1300
Set Height 620
Set Padding 20
Set Theme "Dracula"
Set TypingSpeed 45ms

Hide
Type "export PS1='$ ' PYTHONWARNINGS=ignore GOOGLE_CLOUD_PROJECT=$DEMO_PROJECT" Enter
Type "alias bq-cost-guard='uv run --quiet bq-cost-guard'" Enter
Type "clear" Enter
Show

Type "cat examples/sql/expensive_select_star.sql" Enter
Sleep 2s
Type "bq-cost-guard check examples/sql" Enter
Sleep 12s
