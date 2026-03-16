use AppleScript version "2.7"
use scripting additions

property repoRoot : "/Users/duke/Documents/github/simple-text-search"
property exitMarker : "__STS_EXIT_CODE__:"
property defaultSearchLimit : "20"

on run argv
	try
		ensureServices()
		
		if (count of argv) is 0 then
			launchNativePicker()
			return ""
		end if
		
		set operationName to item 1 of argv
		return runOperation(operationName, argv)
	on error errMsg number errNum
		if (count of argv) is 0 then
			display alert "Snippet Tool Error" message prettyErrorMessage(errMsg) as critical
			return ""
		end if
		error errMsg number errNum
	end try
end run

on runOperation(operationName, argv)
	if operationName is "search" then
		if (count of argv) < 2 then error "search requires: query [limit]" number 64
		set queryText to item 2 of argv
		set limitValue to defaultSearchLimit
		if (count of argv) >= 3 then set limitValue to item 3 of argv
		return runSnippetTool("search " & quoted form of queryText & " --limit " & quoted form of limitValue)
	else if operationName is "resolve" then
		if (count of argv) < 2 then error "resolve requires: id" number 64
		return runSnippetTool("resolve " & quoted form of (item 2 of argv))
	else if operationName is "add" then
		if (count of argv) < 2 then error "add requires: payload-json" number 64
		return runSnippetToolWithStdin("add -", item 2 of argv)
	else if operationName is "delete" then
		if (count of argv) < 2 then error "delete requires: id" number 64
		return runSnippetTool("delete " & quoted form of (item 2 of argv))
	else if operationName is "bulk-upsert" then
		if (count of argv) < 2 then error "bulk-upsert requires: payload-json" number 64
		return runSnippetToolWithStdin("bulk-upsert -", item 2 of argv)
	else if operationName is "bulk-delete" then
		if (count of argv) < 2 then error "bulk-delete requires: payload-json" number 64
		return runSnippetToolWithStdin("bulk-delete -", item 2 of argv)
	else if operationName is "interactive" then
		launchNativePicker()
		return ""
	else
		error "Unsupported operation: " & operationName & return & usageText() number 64
	end if
end runOperation

on launchNativePicker()
	-- GOTCHA: keep AppleScript no-arg behavior mapped to the native picker so
	-- existing Shortcuts/hotkeys continue working after UI cutover.
	runInRepo("./scripts/launch-snippet-picker")
end launchNativePicker

on runInteractiveFlow()
	set actionDialog to display dialog "Search snippets or add a new one." default answer "" buttons {"Cancel", "Add", "Search"} default button "Search"
	set userInput to text returned of actionDialog
	set selectedAction to button returned of actionDialog
	
	if selectedAction is "Add" then
		addSnippetInteractively(userInput)
		return
	end if
	
	set queryText to trimWhitespace(userInput)
	if queryText is "" then
		display alert "Search query is empty." message "Enter a query or choose Add." as warning
		return
	end if
	
	set searchJson to runSnippetTool("search " & quoted form of queryText & " --limit " & quoted form of defaultSearchLimit)
	set choiceMappings to searchChoiceMappingsFromJson(searchJson)
	
	if (count of choiceMappings) is 0 then
		set noMatchDialog to display dialog "No snippets matched this query." buttons {"Cancel", "Add"} default button "Add"
		if button returned of noMatchDialog is "Add" then addSnippetInteractively(queryText)
		return
	end if
	
	set addChoiceLabel to "[Add new snippet]"
	set pickerOptions to {}
	repeat with oneMapping in choiceMappings
		set end of pickerOptions to (item 2 of oneMapping)
	end repeat
	set end of pickerOptions to addChoiceLabel
	
	set picked to choose from list pickerOptions with prompt "Select a snippet to copy." default items {item 1 of pickerOptions} without empty selection allowed
	if picked is false then return
	
	set selectedLabel to item 1 of picked
	if selectedLabel is addChoiceLabel then
		addSnippetInteractively(queryText)
		return
	end if
	
	set snippetId to idForChoiceLabel(choiceMappings, selectedLabel)
	set resolveJson to runSnippetTool("resolve " & quoted form of snippetId)
	set resolvedText to jsonFieldValue(resolveJson, "text")
	copyToClipboard(resolvedText)
	display notification "Snippet copied to clipboard." with title "Snippet Tool"
end runInteractiveFlow

on addSnippetInteractively(initialText)
	set firstPrompt to display dialog "Snippet text" default answer initialText buttons {"Cancel", "Save"} default button "Save"
	set snippetText to text returned of firstPrompt
	set snippetText to trimWhitespace(snippetText)
	if snippetText is "" then
		display alert "Snippet text is empty." message "Nothing was saved." as warning
		return
	end if
	
	set namePrompt to display dialog "Optional snippet name" default answer "" buttons {"Skip", "Save"} default button "Save"
	set snippetName to ""
	if button returned of namePrompt is "Save" then
		set snippetName to trimWhitespace(text returned of namePrompt)
	end if
	
	set payloadJson to buildAddPayloadJson(snippetText, snippetName)
	set addJson to runSnippetToolWithStdin("add -", payloadJson)
	set createdText to jsonFieldValue(addJson, "text")
	copyToClipboard(createdText)
	display notification "Snippet saved and copied to clipboard." with title "Snippet Tool"
end addSnippetInteractively

on searchChoiceMappingsFromJson(searchJson)
	set pyCode to "import json,sys"
	set pyCode to pyCode & linefeed & "payload=json.load(sys.stdin)"
	set pyCode to pyCode & linefeed & "for candidate in payload.get('candidates', []):"
	set pyCode to pyCode & linefeed & "    cid=str(candidate.get('id','')).strip()"
	set pyCode to pyCode & linefeed & "    if not cid:"
	set pyCode to pyCode & linefeed & "        continue"
	set pyCode to pyCode & linefeed & "    display=' '.join(str(candidate.get('display','')).split())"
	set pyCode to pyCode & linefeed & "    subtitle=' '.join(str(candidate.get('subtitle') or '').split())"
	set pyCode to pyCode & linefeed & "    if subtitle:"
	set pyCode to pyCode & linefeed & "        label=f'{display} - {subtitle}'"
	set pyCode to pyCode & linefeed & "    else:"
	set pyCode to pyCode & linefeed & "        label=display"
	set pyCode to pyCode & linefeed & "    label=label.replace('\\t',' ').replace('\\n',' ')"
	set pyCode to pyCode & linefeed & "    print(f'{cid}\\t{label}')"
	set rawLines to runPythonWithInput(pyCode, searchJson)
	set lineItems to splitLines(rawLines)
	set mappings to {}
	repeat with oneLine in lineItems
		set previousDelimiters to AppleScript's text item delimiters
		set AppleScript's text item delimiters to tab
		set parts to text items of (contents of oneLine)
		set AppleScript's text item delimiters to previousDelimiters
		
		if (count of parts) >= 2 then
			set snippetId to item 1 of parts
			set labelParts to items 2 thru -1 of parts
			set previousDelimiters to AppleScript's text item delimiters
			set AppleScript's text item delimiters to tab
			set snippetLabel to labelParts as text
			set AppleScript's text item delimiters to previousDelimiters
			if snippetId is not "" then set end of mappings to {snippetId, snippetLabel}
		end if
	end repeat
	return mappings
end searchChoiceMappingsFromJson

on idForChoiceLabel(choiceMappings, selectedLabel)
	repeat with oneMapping in choiceMappings
		set snippetId to item 1 of oneMapping
		set snippetLabel to item 2 of oneMapping
		if snippetLabel is selectedLabel then return snippetId
	end repeat
	error "Could not map selected snippet to an id." number 65
end idForChoiceLabel

on buildAddPayloadJson(snippetText, snippetName)
	set pyCode to "import json,sys"
	set pyCode to pyCode & linefeed & "text=sys.argv[1]"
	set pyCode to pyCode & linefeed & "name=sys.argv[2].strip()"
	set pyCode to pyCode & linefeed & "payload={'text': text}"
	set pyCode to pyCode & linefeed & "if name:"
	set pyCode to pyCode & linefeed & "    payload['name']=name"
	set pyCode to pyCode & linefeed & "print(json.dumps(payload,separators=(',',':')))"
	set shellCmd to "/usr/bin/python3 -c " & quoted form of pyCode & " " & quoted form of snippetText & " " & quoted form of snippetName
	return runInRepo(shellCmd)
end buildAddPayloadJson

on jsonFieldValue(jsonPayload, fieldName)
	set pyCode to "import json,sys"
	set pyCode to pyCode & linefeed & "payload=json.load(sys.stdin)"
	set pyCode to pyCode & linefeed & "value=payload.get(sys.argv[1], '')"
	set pyCode to pyCode & linefeed & "if value is None:"
	set pyCode to pyCode & linefeed & "    value=''"
	set pyCode to pyCode & linefeed & "if not isinstance(value, str):"
	set pyCode to pyCode & linefeed & "    value=str(value)"
	set pyCode to pyCode & linefeed & "sys.stdout.write(value)"
	set shellCmd to "printf %s " & quoted form of jsonPayload & " | /usr/bin/python3 -c " & quoted form of pyCode & " " & quoted form of fieldName
	return runInRepo(shellCmd)
end jsonFieldValue

on copyToClipboard(textValue)
	if textValue is "" then error "Resolved snippet text is empty." number 65
	
	set clipboardWritten to false
	try
		set the clipboard to textValue
		set clipboardWritten to true
	end try
	
	try
		runInRepo("printf %s " & quoted form of textValue & " | /usr/bin/pbcopy")
		set clipboardWritten to true
	end try
	
	if clipboardWritten is false then
		error "Unable to write selected snippet to clipboard." number 1
	end if
end copyToClipboard

on splitLines(textValue)
	if textValue is "" then return {}
	set previousDelimiters to AppleScript's text item delimiters
	set AppleScript's text item delimiters to return
	set lineItems to text items of textValue
	set AppleScript's text item delimiters to previousDelimiters
	
	set nonEmpty to {}
	repeat with oneLine in lineItems
		if (contents of oneLine) is not "" then set end of nonEmpty to (contents of oneLine)
	end repeat
	return nonEmpty
end splitLines

on trimWhitespace(rawText)
	set pyCode to "import sys"
	set pyCode to pyCode & linefeed & "sys.stdout.write(sys.stdin.read().strip())"
	return runPythonWithInput(pyCode, rawText)
end trimWhitespace

on prettyErrorMessage(rawText)
	try
		set pyCode to "import json,sys"
		set pyCode to pyCode & linefeed & "raw=sys.stdin.read().strip()"
		set pyCode to pyCode & linefeed & "if not raw:"
		set pyCode to pyCode & linefeed & "    sys.exit(0)"
		set pyCode to pyCode & linefeed & "try:"
		set pyCode to pyCode & linefeed & "    payload=json.loads(raw)"
		set pyCode to pyCode & linefeed & "    error=payload.get('error') if isinstance(payload, dict) else None"
		set pyCode to pyCode & linefeed & "    if isinstance(error, dict):"
		set pyCode to pyCode & linefeed & "        code=error.get('code', 'ERROR')"
		set pyCode to pyCode & linefeed & "        message=error.get('message', raw)"
		set pyCode to pyCode & linefeed & "        print(f'{code}: {message}')"
		set pyCode to pyCode & linefeed & "    else:"
		set pyCode to pyCode & linefeed & "        print(raw)"
		set pyCode to pyCode & linefeed & "except Exception:"
		set pyCode to pyCode & linefeed & "    print(raw)"
		return runPythonWithInput(pyCode, rawText)
	on error
		return rawText
	end try
end prettyErrorMessage

on runPythonWithInput(pyCode, inputText)
	set shellCmd to "printf %s " & quoted form of inputText & " | /usr/bin/python3 -c " & quoted form of pyCode
	return runInRepo(shellCmd)
end runPythonWithInput

on ensureServices()
	runInRepo("make up-if-down >/dev/null")
end ensureServices

on runSnippetTool(argumentsText)
	return runWithCapturedExitCode("uv run snippet-tool " & argumentsText)
end runSnippetTool

on runSnippetToolWithStdin(argumentsText, payloadJson)
	set shellCmd to "printf %s " & quoted form of payloadJson & " | uv run snippet-tool " & argumentsText
	return runWithCapturedExitCode(shellCmd)
end runSnippetToolWithStdin

on runInRepo(commandText)
	-- GOTCHA: Shortcuts runs shell actions with a minimal PATH, so tools like uv,
	-- docker, and brew-installed binaries may be missing unless we bootstrap PATH.
	set shellCmd to "export PYENV_ROOT=$HOME/.pyenv; export PATH=$HOME/.pyenv/shims:$HOME/.pyenv/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin:/usr/bin:/bin:/usr/sbin:/sbin; cd " & quoted form of repoRoot & " && " & commandText
	return do shell script shellCmd
end runInRepo

on runWithCapturedExitCode(commandText)
	set wrappedCmd to "{ " & commandText & "; printf '\\n" & exitMarker & "%s' $?; } 2>&1"
	set rawOutput to runInRepo(wrappedCmd)
	
	set previousDelimiters to AppleScript's text item delimiters
	set AppleScript's text item delimiters to return
	set outputLines to text items of rawOutput
	set AppleScript's text item delimiters to previousDelimiters
	
	if (count of outputLines) is 0 then return ""
	
	set lastLine to item -1 of outputLines
	if lastLine starts with exitMarker then
		set statusText to text ((length of exitMarker) + 1) thru -1 of lastLine
		set exitCode to statusText as integer
		if (count of outputLines) > 1 then
			set bodyLines to items 1 thru -2 of outputLines
			set previousDelimiters to AppleScript's text item delimiters
			set AppleScript's text item delimiters to return
			set bodyText to bodyLines as text
			set AppleScript's text item delimiters to previousDelimiters
		else
			set bodyText to ""
		end if
		
		if exitCode is not 0 then error bodyText number exitCode
		return bodyText
	end if
	
	return rawOutput
end runWithCapturedExitCode

on usageText()
	return "Usage: osascript snippet_tool_router.applescript [interactive]" & return & "CLI operations: search <query> [limit], resolve <id>, add <payload-json>, delete <id>, bulk-upsert <payload-json>, bulk-delete <payload-json>"
end usageText
