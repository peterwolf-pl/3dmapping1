"""Playlist ordering and backward-compatible project decoding."""

def next_index(current, count, loop):
    if count<=0 or current<0 or current>=count:
        return None
    if current+1<count:
        return current+1
    return 0 if loop else None

def project_playlist(data):
    entries=data.get("playlist")
    if entries is None:
        entries=[data["media"]] if data.get("media") else []
    if not isinstance(entries,list) or any(not isinstance(p,str) or not p.strip() for p in entries):
        raise ValueError("Nieprawidłowa playlista w pliku projektu.")
    return list(entries)
