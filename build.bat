REM
REM  ������ ������������.
REM  ������� ����������� �������� � �������� dist.
REM
.\venv\Scripts\pyinstaller.exe ^
--windowed ^
--noconfirm ^
--paths src ^
--add-data "src\genres.json:." ^
--add-data "src\radios.json:." ^
--add-data "src\config.json:." ^
--add-data "src\config.default.json:." ^
--add-data "src\style.css:." ^
--optimize 2 ^
-i .\src\rc\icons\headphone.ico ^
src\INetRadio.py
