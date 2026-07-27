[![pypresence](https://img.shields.io/badge/using-pypresence-00bb88.svg?style=for-the-badge&logo=discord&logoWidth=20)](https://github.com/qwertyquerty/pypresence)
# Netease-Cloud-Music-RPC-for-Discord-MacOS
![image](https://user-images.githubusercontent.com/68060422/212686740-754ef04a-8a45-4101-b3d0-2990d545a0a5.png)  
Scuffed Python code allowing the display of songs currently played with Netease Cloud Music on MacOS  
网易云音乐在Discord上显示正在播放的歌曲（MacOS)

## Setup
1. Create a new application on discord developer portal: https://discord.com/developers/applications.
2. Install the dependencies: `pip install -r requirements.txt`.
3. Export the application ID (it is read from the environment, never hardcoded):
   `export NETEASE_RPC_CLIENT_ID=123456789012345678`
   Optionally override the log file location with `NETEASE_RPC_LOG_PATH`.
4. Run the script: `python main.py`. (Needs to change the song once for it to show up)
