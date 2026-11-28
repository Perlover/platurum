"""Platurum, track backup-format (BR-258): recorded channel backup strings and what they hold — the expected values
of tests/test_channel_backup_format.py, recorded OUTSIDE the code under test:

- LEGACY_*: the three strings of upstream Electrum in tests/test_lnutil.py (v0, v1, v3) and one string made by
  Platurum 1.0.0 (base revision 4026af52b, mock wallet "9dk" + passphrase "bob", its peer the mock wallet "9dk" +
  passphrase "alice", create_test_channels with random_seed 0x07 * 32); *_IMPORTED is what the BASE code wrote
  into imported_channel_backups when importing each (run on a git archive of 4026af52b, twice: the second import
  left the same record and raised nothing).
- KEYED_STRING: a string of the new format made by this track's tree with the same recorder, from the same
  channel. RECORD is the record both strings carry: every key of that channel follows from "9dk", the two
  passphrases and the seed, so the recorder makes RECORD again at each run, on the base and on this tree alike.
  The cells' open_channel() (tests/channel_backup_helpers.py) has another peer, "9dk" + passphrase "peer": its
  channel has the same CHANNEL_ID, but another node_id and remote_payment_pubkey, so its record is not RECORD.
Recorder and raw outputs: .apk-build/evidence/backup-format/recorded/ (outside the tree).
"""

# testnet (the upstream vectors are @as_testnet)
LEGACY_V0 = (
    'channel_backup:Adn87xcGIs9H2kfp4VpsOaNKWCHX08wBoqq37l1cLYKGlJamTeoaLEwpJA81l1BXF3GP/mRxqkY+whZG9l51G8izIY/kmMS'
    'vnh0DOiZEdwaaT/1/MwEHfsEomruFqs+iW24SFJPHbMM7f80bDtIxcLfZkKmgcKBAOlcqtq+dL3U3yH74S8BDDe2L4snaxxpCjF0JjDMBx1UR/'
    '28D+QlIi+lbvv1JMaCGXf+AF1+3jLQf8+lVI+rvFdyArws6Ocsvjf+ANQeSGUwW6Nb2xICQcMRgr1DO7bO4pgGu408eYRr2v3ayJBVtnKwSwd4'
    '9gF5SDSjTDAO4CCM0uj9H5RxyzH7fqotkd9J80MBr84RiBXAeXKz+Ap8608/FVqgQ9BOcn6LhuAQdE5zXpmbQyw5jUGkPvHuseR+rzthzncy01'
    'odUceqTNg=='
)

LEGACY_V0_CHANNEL_ID = 'fe13acd33700e2dc135c833b790eb75e1ed71429773b36192315f3fede7f7696'
LEGACY_V0_IMPORTED = (
    '0000017e634853dc47f0bc2f2e0d1054b302fcb414371ddbd889f29ba8aa4e8b62c772ce9bad44ff8521d9f57fd202ad7cdedceb934f00'
    '56f42d0f3aa7a576b505332a02bf82e22f99dcd7ac1de4aad5152ce48f0694c46ec582567f379e0adbf81e2d0f97767fdefef315231936'
    '3b772914d71e5eb70e793b835c13dce20037d3ac13fe01003e746231716673786c6c776c3265646363706172396a617339777378643476'
    '686365776c7871776d6e307732376b75726b6d65336a766b64716e346d73647002a1bbc818e2e88847016a93c223eb4adef7bb8becb370'
    '9c75c556b6beb3afe7bd022f28b7d8d1f05768ada3df1b0966083b8058e1e7197c57393e302ec118d7f0aef003d002166c696768746e69'
    '6e672e656c65637472756d2e6f72670b26'
)

LEGACY_V1 = (
    'channel_backup:AVYIedu0qSLfY2M2bBxF6dA4RAxcmobp+3h9mxALWWsv5X7hhNg0XYOKNd11FE6BJOZgZnIZ4CCAlHtLNj0/9S5GbNhbNZi'
    'QXxeHMwC1lHvtjawkwSejIJyOI52DkDFHBAGZRd4fJjaPJRHnUizWfySVR4zjd08lTinpoIeL7C7tXBW1N6YqceqV7RpeoywlBXJtFfCCuw0hn'
    'UKgq3SMlBKapkNAIgGrg15aIHNcYeENxCxr5FD1s7DIwFSECqsBVnu/Ogx2oii8BfuxqJq8vuGq4Ib/BVaSVtdb2E1wklAor/CG0p9Fg9mFWND'
    '98JD+64nz9n/knPFFyHxTXErn+ct3ZcStsLYynWKUIocgu38PtzCJ7r5ivqOw4O49fbbzdjcgMUGklPYxjuinETneCo+dCPa1uepOGTqeOYmnj'
    'VYtYZYXOlWV1F5OtNoM7MwwJjAbz84='
)

LEGACY_V1_CHANNEL_ID = 'fe13acd33700e2dc135c833b790eb75e1ed71429773b36192315f3fede7f7696'
LEGACY_V1_IMPORTED = (
    '0100017e634853dc47f0bc2f2e0d1054b302fcb414371ddbd889f29ba8aa4e8b62c772ce9bad44ff8521d9f57fd202ad7cdedceb934f00'
    '56f42d0f3aa7a576b505332a02bf82e22f99dcd7ac1de4aad5152ce48f0694c46ec582567f379e0adbf81e2d0f97767fdefef315231936'
    '3b772914d71e5eb70e793b835c13dce20037d3ac13fe01003e746231716673786c6c776c3265646363706172396a617339777378643476'
    '686365776c7871776d6e307732376b75726b6d65336a766b64716e346d73647002a1bbc818e2e88847016a93c223eb4adef7bb8becb370'
    '9c75c556b6beb3afe7bd022f28b7d8d1f05768ada3df1b0966083b8058e1e7197c57393e302ec118d7f0aef003d0020e3139352e323031'
    '2e3230372e36310b260308d686712782a44b0cef220485ad83dae77853a5bf8501a92bb79056c9dcb25a'
)

LEGACY_V3 = (
    'channel_backup:ARHqOO7du8fTSdHVOr5BaL3EGiFJT4RZ6kDLlPNJ3nHB0X+u6zVGE4jEkyt8JlsEJmLOsxGl4dH12/FgoAUJlr4A6h0xM9x'
    'O0XUkhz3+rWtx6/DPw16cqrfnSr90zJw67jeQHQVHfmAZVgKR+BEsGnGY/4cx6OEtobQSTFfwdVq6G5NgPxokP5828eklQ0lDmtYxXz+TPCrx9'
    '7Nkrs5wdAInJKVVYtmVXw6AbenxsrRwKW7NtuuZ6D1iYkfFEvQ8XDYXDbietqzOLrGIjBUrz+SyYIlhdRON4kb+RN0t4e0V05aqeTDTlETIKg7'
    '/gBIgYhEySBv702/VQjW1kXvoNifjUj5mHbpAbTLm/vBNGM73cG0h6S8yTQ2b6wGBMLeS3Lf6SdSssv7lS+LOR7bIvtfNOtMVREPjXhTVk4ACw'
    'o23bzd7pWv5Is/XRf5T2gqSZvM9aozYieBgD4BXMK7aA/7bUKxYGa0G9DYbWOFKGFcKYHTvdENWJfZ17xIb1eeHws9uzcY='
)

LEGACY_V3_CHANNEL_ID = 'd5f5ba1841efde95e01b411e6211a5bb3dcb5856244d7cd269ed3dba22a86a4d'
LEGACY_V3_IMPORTED = (
    '030001a73df0a2ac3dc4764254a3b0227a72768f229cf419f80d1653efc07584517e307c5e51f115741b92c9746dc0e6f2f31f2830ec00'
    '3f35d74a1abd0d106a3e07e90340100003933884aaf1d6b108397e5efe5c86bcf2d8ca8d2f700eda99db9214fc2712b1344d6aa822ba3d'
    'ed69d27c4d245658cb3dbba511621e411be095deef4118baf5d500003e746231717a7836787a6461766a6c61776d6b64366a3433767178'
    '636c7677366c6a3761736567706d6a71306b366533786c7a747a68796571706b75776d6702039b955bef1e02d5b5e8f592d9ed15ea2be4'
    '9f5ee979c88071b1485cfe78a6da026c9e1e2ce5ae47a36df3bb90dbeb6d7874086e3a4ab1ea2a6211331dbd285973f003d0020e31332e'
    '3234382e3232322e313937072600f406b0899040d762a326035631c2ce38b22c2db18102ab9e3c666c87d9e0ab65a21d6110f9af75def0'
    '1f2145ef1338dfa53c2fb2a58dd9ae0ecf3358ee663783'
)

# mainnet: Platurum 1.0.0 (base 4026af52b) and this track
LEGACY_PLATURUM_1_0_0 = (
    'channel_backup:AUf3PI61Z7RK7lSbakIKIjGRYYzh4mGDyR3FSVWSpGPSoFRsCt4xtGmjcVX+sKq18TCzprPAGLQcX8v5Q4E5+xPc0lT5Zl+'
    '9CVELaiy+6BTfPmOsx8C+xesrI25IxQrq3gaCAxEY3U2wbWT1kgExAmtEp7bDqn7hYjeRtYu677jb4net6vIG3a9XvvYk3UMbliO8YyYzA7H9p'
    'NgYh4urL316/mB+DJN4mgDtbrAlCn6Qp2OlK8tzRySh/GqClqOqdb93hQ37n2NSEdybK+l5xLoHmF/gLo5ErinhXPyHFxnK1H4n2yuiKO/yJug'
    '2i1qT9DmctvDNVHIhJVc8FjDV8/ePoRQpNj0eJM45OnX5nrzuHXmtWTzTLLKyv9J87NgmOtLlTIComafUKCksHtMTRwhUfCz0dcu5TBE2S0KRs'
    'POdO48uGMK1P/G7mTF83or9/L40fLf1rsW3ay543/i1z+WpQyEcwGHtxNL/Jej+qwmlMZQOdA=='
)

CHANNEL_ID = 'e094d2c66ca58f27022c1ad6ab5de5623742aad073d501d215773a4e8e6fb04b'
RECORD = (
    '030000632fb7e2161bfb38278d996af0f4884f7f412d3b1cdc62535ae657455bfef2788a46682d6aecabd069e033b16d580857dc503f6b'
    '7148a7b67b9c32d357b75ac003401000025b0b310e1597671e1820bec83b1411e2d79c5d8806aff63e097ac723f9fa6cb14bb06f8e4e3a'
    '7715d201d573d0aa423762e55dabd61a2c02278fa56cc6d294e000003e626331716a3835716d75716c726b75793368686c75386e6b616c'
    '63653973637932706b3974307876367a32373973786c6b65776b32686773396b7675766a038daea1e9d802e8c1ecdf9e1f0e86a3895ad1'
    'dc5fe5ceae2a281b0abd3e189932038d2e473ba2c4e117039dea80e4f4dab432020548b6f5bc073fb0da10c453c8930400050000000000'
    'd30303cb407523e4bb888054bf9c33bc8457a3f308a1fd0f7a589aedf9db043bdf5e6b544aafab78e8ab19fc9e3325121c71859c00c12d'
    '095f8e53dd8ca577cd'
)

KEYED_STRING = (
    'channel_backup:gcvPJvjy8cnGAaaEUrQL9MQD+gu+F0NAYAP8p2b00Jn2Hu3hJJxqyx8W2CvgRyrAja+CdOn0THStyRXQQKX9hW+O/8YTArl'
    'OE2jG/EiHUuv7bUKbj6ZgKa007CZ5Y2bHbwZqR8GIhlzuonSHdZaWiZl5iLrJ2cAXNNLZV/cn3AQqjaiWOCjzkceQWKqwPMLHVr1U4Uu9K6yHH'
    'K9/R8SLGje92YBvY0trBspeXy67IlEWTWzuiwbnjlE09GyqTcS4Z/gLyv1kxTrfnt/MFTcnBJ1UujYEr65xPBW0yw+Irm53624mSUs+RetAVLU'
    'WJi2O1A2ZuvBuvZaZwconqsRjYh4eZqgg6P+cHzgQ+V5i9eqh3GKaHx6f1js+/J4mIQUi0i0E2YiBLiBLFdJf9SnqmCPd1WZhCug7Yyc47Eemh'
    'wR0Y9eEeJm6b/UpSecFtI3Jm1aFbFQkI9kXc5eKuD4pc4tmGtMSTUJEK7bd6VWio47YUBnEYoM='
)

BOB_FINGERPRINT = 'zpub6nN4vnn9eWzSvRNm3UYzVwMZoZZGbeWb973Nu1yMVS17tVbxEQ6C7QDCc5NNk5T6jPYhXnNBVLHWVdMxGHuHNrxaSLvbD3VPzfi4RW6yE5a'
