.\venv\Scripts\pyinstaller.exe ^
--windowed ^
--noconfirm ^
--add-data "genres.json:." ^
--add-data "radios.json:." ^
--add-data "config.json:." ^
--optimize 2 ^
-i ./rc/icons/headphone.ico ^
INetRadio.py