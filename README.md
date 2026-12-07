# Tableau CLI

![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4)
![Tableau Desktop: 2026.3.0](https://img.shields.io/badge/Tableau%20Desktop-2026.3.0-E97627)
![Status: reference snapshot](https://img.shields.io/badge/status-reference%20snapshot-lightgrey)

An unofficial command-line tool for automating local Tableau Desktop workbooks. It was built to make repeatable authoring and inspection possible from scripts.

- Create worksheets, dashboards, and stories. Work with fields, marks, filters, calculations, parameters, and dashboard actions.
- Inspect shelves, fields, workbook structure, and rendered views. Batch commands in one process.
- Run in a private Windows desktop session on a working copy. Tableau runs the authoring commands and saves or exports the result.

## Requirements

- Windows and a working, licensed installation of **Tableau Desktop 2026.3.0**. The build checks native module hashes, so compatibility depends on the exact build.
- [uv](https://docs.astral.sh/uv/). The launcher prepares Python 3.13. The session launcher installs its pinned dependencies via uv, including [Frida](https://frida.re/).
- A local packaged workbook (`.twbx`) you can open in Tableau. You need the name of one of its worksheets for the one-time command catalogue setup.
- The External Client API schema fixture from [Tableau's official MCP repository](https://github.com/tableau/tableau-mcp). The fixture is used by the bridge. Running an MCP server is unnecessary.

## Setup

Run these commands in PowerShell from the cloned repository. Replace the example paths and worksheet name with your own.

```powershell
.\tableau-cli.cmd --setup-env
.\tableau-cli.cmd --help

$env:TABLEAU_EXE = 'C:\Program Files\Tableau\Tableau 2026.3\bin\tableau.exe'
$env:TABLEAU_MCP_ROOT = 'C:\src\tableau-mcp'
$env:TABLEAU_WORK_ROOT = 'C:\TableauCLI'
$workbook = 'C:\work\Sample.twbx'

$fixture = 'src/desktop/externalApi/__fixtures__/externalClientApi-openapi.json'
$destination = Join-Path $env:TABLEAU_MCP_ROOT $fixture
New-Item -ItemType Directory -Force (Split-Path $destination) | Out-Null
$revision = '2890d11c6723cd6f110d9dd0f6d24fdcde0f1fd1'
Invoke-WebRequest "https://raw.githubusercontent.com/tableau/tableau-mcp/$revision/$fixture" -OutFile $destination

uv run --no-project --script probe_command_registry.py $workbook 'Sheet 1' tableau_command_descriptions.json --tableau $env:TABLEAU_EXE
.\tableau-cli.cmd search 'trend line'
```

The last setup step reads the command catalogue from your local Tableau build and saves it in the checkout. It uses a temporary copy of the workbook.

## Use a session

In the same PowerShell window, start a session and wait for the `ready` message.

```powershell
uv run --no-project --script replica/session.py "$env:TABLEAU_WORK_ROOT\Sessions\demo" $workbook
```

In a second PowerShell window, from the same checkout:

```powershell
$env:TABLEAU_SESSION = 'C:\TableauCLI\Sessions\demo'
.\tableau-cli.cmd read sheets
.\tableau-cli.cmd sheet create --help
.\tableau-cli.cmd help tabdoc:set-axis-title
'{"name":"Example Worksheet"}' | Set-Content -Encoding ascii "$env:TABLEAU_SESSION\create-sheet.json"
.\tableau-cli.cmd sheet create "@$env:TABLEAU_SESSION\create-sheet.json"
.\tableau-cli.cmd workbook save
```

Use grouped commands for routine work, `run` for individual native commands, and `batch` for a command file. Run `read --help` for supported inspection commands. If you use `datasource connect`, set `TABLEAU_DATA_DIR` to the directory holding your source files before running the command. Save before stopping the session. To stop it, create an empty `stop` file in the session directory.

## Compatibility and status

This is a reference snapshot. The native API, command IDs, and controls can change between Tableau builds. Some operations use Tableau's local External Client API. Others drive its native Desktop controls with Frida. The bridge binds to localhost. Run it only with workbooks you trust.

See [command notes](command_notes/) for examples and observed differences between commands. For local tests, generate the catalogue and run `uv run --no-project --with frida==17.26.2 python -m unittest discover`.

Tableau is a Salesforce trademark. This independent project is unaffiliated with Salesforce.
