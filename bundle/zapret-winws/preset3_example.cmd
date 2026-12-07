start "zapret2" /min "%~dp0winws2.exe" ^
--wf-tcp=443 ^
--lua-init=@"%~dp0lua\zapret-lib.lua" --lua-init=@"%~dp0lua\zapret-antidpi.lua" ^
--filter-tcp=443 --hostlist="%~dp0youtube.txt" ^
--lua-desync=wssize:wsize=1:scale=6 ^
--payload=tls_client_hello ^
--lua-desync=multidisorder:pos=1,midsld
