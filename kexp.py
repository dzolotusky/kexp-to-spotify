import datetime

import requests
import spotipy
import spotipy.util as sputil

PLAY_URL = 'https://legacy-api.kexp.org/play/?limit=200&end_time={}&ordering=-airdate&channel=1'
SHOW_URL = 'https://legacy-api.kexp.org/show/?showid='


def make_url(time) -> str:
    """create the URL to get all the plays for a single date"""
    return PLAY_URL.format(time)


def plays_for_date(time):
    """fetch all the plays for a single date"""
    url = make_url(time)
    response = requests.get(url)
    return response.json()['results']


def scrape_date(time):
    plays = plays_for_date(time)
    # `plays` has a lot of repeated info, so we gzip the output files, which
    # gets them about 10x smaller. this probably isn't entirely necessary, but
    # I was running this on an ec2 instance without a lot of disk space.
    # with gzip.open('{}/{}.txt.gz'.format(output_dir, date.isoformat()), 'w') as f:
    #    for play in plays:
    #        f.write(bytes(json.dumps(play) + "\n", 'utf-8'))
    return plays


def no_john_or_cheryl(cur_show):
    no_john = True;
    show_response = requests.get(SHOW_URL + str(cur_show))
    shows = show_response.json()['results']
    if (len(shows) < 1):
        print("Play with less than 1 show")
        return False
    if (len(shows) > 1):
        print("Play with multiple shows")
        return False

    cur_show_name = shows[0]["program"]["name"]

    hosts = shows[0]['hosts']
    print("show = " + shows[0]["program"]["name"])

    if "Street Sounds" in cur_show_name:
        return True

    for host in hosts:
        print("host = " + host['name'])
        is_john = host['name'] == "John Richards" or host['name'] == "Cheryl Waters"
        no_john = no_john and not is_john

    return no_john


def search_track(sp, artist, track):
    """Search Spotify for a track. KEXP medley titles can exceed the API's
    250-char query cap, so when a search 400s, retry with shorter titles
    (truncated to fit, then just the song name before the medley listing)
    until one of them finds a match."""
    try:
        return sp.search(q='artist:' + artist + ' track:' + track, limit=1)
    except spotipy.SpotifyException as e:
        if e.http_status != 400:
            raise
        budget = 250 - len('artist:' + artist + ' track:')
        candidates = []
        fit = track[:budget]
        last_space = fit.rfind(' ')
        if last_space > 0:
            fit = fit[:last_space]
        candidates.append(fit)
        # the real song usually precedes the medley listing, e.g.
        # "James at 16 (Heavy medley): The Cross/..."
        markers = [track.find(' ('), track.find(': '), track.find(' /')]
        positions = [p for p in markers if p > 0]
        head = track[:min(positions)].strip() if positions else ''
        if head and head not in candidates:
            candidates.append(head)
        result = None
        for name in candidates:
            print('  query too long, retrying as: ' + name)
            try:
                result = sp.search(q='artist:' + artist + ' track:' + name, limit=1)
            except spotipy.SpotifyException as retry_error:
                if retry_error.http_status != 400:
                    raise
                continue
            if result['tracks']['items']:
                return result
        if result is None:
            raise e
        return result


if __name__ == "__main__":
    # credentials come from the environment: SPOTIPY_CLIENT_ID,
    # SPOTIPY_CLIENT_SECRET, SPOTIPY_REDIRECT_URI (http://www.kexp.org in your
    # Spotify dashboard app). The token is cached as .cache-<SPOTIFY_USERNAME>
    # if that env var is set, or .cache otherwise.
    token = sputil.prompt_for_user_token(scope='playlist-modify-public')
    sp = spotipy.Spotify(auth=token)
    me = sp.current_user()['id']

    plays = []

    month_string = '2026-12-'

    playlists = {}

    visited_plays = []

    for i in range(5, 20):
        date = month_string + str(i)
        print("reading data for {}".format(date))
        # 21 is UTC for 2 PM in Seattle now (it'll be 22 later when Seattle is 8 behind and not 7)
        plays = scrape_date(date + "T" + "22:15:00" + "Z")

        cur_show = 0
        cur_show_name = None
        no_john = True
        last_is_not_john = False

        is_monday = datetime.datetime.strptime(plays[-1]['airdate'], "%Y-%m-%dT%H:%M:%SZ").weekday()

        while (plays and (is_monday or not last_is_not_john)):
            last_play = plays[-1]
            is_monday = 0 == datetime.datetime.strptime(last_play['airdate'], "%Y-%m-%dT%H:%M:%SZ").weekday()
            last_is_not_john = no_john_or_cheryl(last_play['showid'])
            if (not last_is_not_john) or is_monday:
                plays.extend(scrape_date(last_play['airdate']))
            else:
                print("verified that last track isn't John's or Cheryl's")

        prev_url = None
        for play in plays:
            if (play['playid'] in visited_plays):
                print("skipping play number:" + str(play['playid']))
                continue

            visited_plays.append(play['playid'])
            if (play['showid'] != cur_show):
                prev_show = cur_show
                cur_show = play['showid']
                no_john = no_john_or_cheryl(cur_show)

                if no_john:
                    print("Show without John or Cheryl: " + str(cur_show))
                else:
                    show_response = requests.get(SHOW_URL + str(cur_show))
                    shows = show_response.json()['results']
                    cur_show_name = shows[0]["program"]["name"] + ' ' + date
                    if not cur_show_name in playlists:
                        playlists[cur_show_name] = []
                    hosts = shows[0]['hosts']
                    print("Show with " + hosts[0]['name'] + " " + str(cur_show))

                if prev_show == 0:
                    assert (no_john)
                    print("verified that first track isn't John's or Cheryl's")

            if (not no_john and play['artist'] and play['track']):
                artist_name = play['artist']['name']
                track_name = play['track']['name']
                try:
                    results = search_track(sp, artist_name, track_name)
                except spotipy.SpotifyException as e:
                    print('SEARCH FAILED: ' + str(e.http_status) + ': artist:' + artist_name + ' track:' + track_name)
                    continue
                if len(results['tracks']['items']) > 0:
                    track = results['tracks']['items'][0]
                    if prev_url == track['uri']:
                        print("just saw " + track['name'] + ' ' + track['uri'])
                    else:
                        print(' ', track['name'] + ' ' + track['uri'])
                        playlists[cur_show_name].append(track['uri'])
                        prev_url = track['uri']
                else:
                    print('FAILED TO FIND TRACK: artist:' + artist_name + ' track:' + track_name)

        assert (no_john)
        print("verified that last track isn't John's or Cheryl's")

    for kexp_playlist in playlists:
        if (len(playlists[kexp_playlist]) > 0):
            playlist = sp.user_playlist_create(me, 'KEXP - ' + kexp_playlist, True)
            playlists[kexp_playlist].reverse()
            sp.user_playlist_add_tracks(playlist_id=playlist['id'], user=me, tracks=playlists[kexp_playlist])
            print('Created ' + playlist['id'] + ' with ' + str(len(playlists[kexp_playlist])) + ' tracks')
            print("Found " + str(len(playlists[kexp_playlist])) + " tracks for " + kexp_playlist)
        else:
            print('Did not create playlist, no tracks found to add')
