from platform_linux.storage import run


def configure_account(target, username, password):
    root = str(target)
    if username != "writer":
        run("chroot", root, "useradd", "--create-home", "--user-group",
            "--home-dir", f"/UserSpace/Home/{username}",
            "--shell", "/bin/bash", "--groups", "audio,video,render,typewriter-network", username)
    run("chroot", root, "chpasswd", input=f"{username}:{password}\n")
    run(
        "chroot", root, "chmod", "0700",
        f"/UserSpace/Home/{username}"
    )

    config = target / "etc/cutefish-dm.conf"
    config.write_text(config.read_text().replace("User=writer\n", f"User={username}\n"))
    if username != "writer":
        run("chroot", root, "install", "-d", "-o", username, "-g", username,
            "-m", "0755", f"/home/{username}/Documents")
