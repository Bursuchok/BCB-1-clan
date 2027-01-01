Run python officer_vacation_check.py
Traceback (most recent call last):
  File "/home/runner/work/BCB-1-clan/BCB-1-clan/officer_vacation_check.py", line 52, in discord_request
    with urllib.request.urlopen(req, timeout=25) as resp:
         ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/urllib/request.py", line 216, in urlopen
    return opener.open(url, data, timeout)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/urllib/request.py", line 525, in open
    response = meth(req, response)
               ^^^^^^^^^^^^^^^^^^^
  File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/urllib/request.py", line 634, in http_response
    response = self.parent.error(
               ^^^^^^^^^^^^^^^^^^
  File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/urllib/request.py", line 563, in error
    return self._call_chain(*args)
           ^^^^^^^^^^^^^^^^^^^^^^^
  File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/urllib/request.py", line 496, in _call_chain
    result = func(*args)
             ^^^^^^^^^^^
  File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/urllib/request.py", line 643, in http_error_default
    raise HTTPError(req.full_url, code, msg, hdrs, fp)
urllib.error.HTTPError: HTTP Error 403: Forbidden

The above exception was the direct cause of the following exception:

Traceback (most recent call last):
  File "/home/runner/work/BCB-1-clan/BCB-1-clan/officer_vacation_check.py", line 575, in <module>
    main()
  File "/home/runner/work/BCB-1-clan/BCB-1-clan/officer_vacation_check.py", line 502, in main
    refresh_vacation_board(
  File "/home/runner/work/BCB-1-clan/BCB-1-clan/officer_vacation_check.py", line 299, in refresh_vacation_board
    created = discord_request(
              ^^^^^^^^^^^^^^^^
  File "/home/runner/work/BCB-1-clan/BCB-1-clan/officer_vacation_check.py", line 67, in discord_request
    raise RuntimeError(f"Discord API {method} {path} -> {e.code}: {body}") from e
RuntimeError: Discord API POST /channels/***/messages -> 403: {"message": "Missing Access", "code": 50001}
Error: Process completed with exit code 1.
