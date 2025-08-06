REM
REM  Сборка дистрибутива.
REM  Смотри каталог distr после запуска.
REM
.\venv\Scripts\pyinstaller.exe ^
--windowed ^
--noconfirm ^
--add-data "genres.json:." ^
--add-data "radios.json:." ^
--add-data "config.json:." ^
--add-data "style.css:." ^
--optimize 2 ^
-i ./rc/icons/headphone.ico ^
INetRadio.py