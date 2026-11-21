# Deploy settings for deploy.ps1.
# Copy this file to deploy.config.psd1 and fill in your own values.
# deploy.config.psd1 holds account details - don't commit or share it.
@{
    # SFTP login
    User      = "your_ssh_username"
    Host      = "ssh.example.com"

    # Server's host key fingerprint. WinSCP shows it the first time you connect,
    # or run: WinSCP.com /command "open sftp://user@host/" "exit"
    HostKey   = "ssh-ed25519 255 xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"

    # Private key in PuTTY (.ppk) format. ~ means your user folder.
    KeyFile   = "~\.ssh\your_key.ppk"

    # Folder on the server that holds app.py, templates/, static/, etc.
    RemoteDir = "/home/protected/sites/recipe_3"

    # Optional: where WinSCP is installed, if not the default location
    # WinScp  = "C:\Program Files (x86)\WinSCP\WinSCP.com"
}
