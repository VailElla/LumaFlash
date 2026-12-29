"""Thumb code generated from devices/v100s/gr_controls/groups.c with rebuild.py.

Only the original Gr implementation, no firmware image or user configuration.
Regenerate with arm-none-eabi-gcc 14.2.1 -Os. Do not edit by hand.
"""

SOURCE_SHA256 = "b3aa0260e8f6337bab2f36d35a0bc882e03b6f3b147e2576a039f59a5f5abf56"
CODE_SHA256 = "d92615c5ccc449a0ed53f30218198e8397a675dfd753665c4177edfeb3b70c38"
START = 0x080e0000
ENTRIES = {
    "gr_deferred": 0x080e0ac0,
    "gr_mount": 0x080e0ad8,
}
CODE = bytes.fromhex(
    "4f f0 00 53 d3 f8 50 06 40 b1 d3 f8 50 36 18 69 00 f0 7e 40 00 f1 26 43 58 42 58 41 70 47 00 00"
    "00 4b 18 47 11 cd 03 08 00 4b 18 47 ad ab 03 08 30 b5 87 b0 04 46 0d 46 14 22 00 21 01 a8 00 f0"
    "37 fd 20 46 00 23 04 4c 2a 46 01 a9 a0 47 08 b1 bd f8 08 00 07 b0 30 bd dd 61 03 08 10 b5 02 68"
    "04 46 10 78 df 28 0e d9 51 78 03 03 89 01 9b b2 01 f4 7c 61 19 43 93 78 03 f0 3f 03 43 ea 01 00"
    "d1 1c 21 60 10 bd bf 28 81 bf 91 1c 52 78 80 01 00 f4 f8 63 8a bf 02 f0 3f 02 51 1c 42 ea 03 00"
    "ef e7 37 b5 05 46 01 91 00 24 01 9b 1b 78 13 b9 20 46 03 b0 30 bd 01 a8 ff f7 d0 ff 01 46 28 46"
    "ff f7 b6 ff 04 44 f0 e7 2d e9 f0 43 8b b0 0c 46 1e 46 19 49 02 93 4f f0 ff 33 cd e9 03 33 bd f8"
    "48 30 ad f8 14 30 90 46 05 46 0d f1 16 03 01 f1 10 02 51 f8 04 0b 43 f8 04 0b 91 42 f9 d1 0a 88"
    "1a 80 d5 f8 20 90 13 9b 1b 78 13 b9 0b b0 bd e8 f0 83 13 a8 ff f7 a2 ff ad f8 04 40 03 46 07 46"
    "01 aa 02 a9 28 46 ad f8 06 80 c8 47 39 46 30 46 ff f7 7e ff 04 44 e6 e7 94 0e 0e 08 2d e9 f0 47"
    "dd f8 24 90 bd f8 20 a0 1c 46 05 46 0e 46 18 46 49 46 90 46 ff f7 a5 ff 27 89 00 eb d0 70 c7 f3"
    "4e 07 a6 eb 60 01 cd e9 08 a9 23 46 a8 eb 07 02 28 46 bd e8 f0 47 ff f7 a7 bf 09 29 10 b5 03 46"
    "0c 46 05 d9 0a 21 b4 fb f1 f1 ff f7 f6 ff 03 46 0a 22 b4 fb f2 f1 02 fb 11 44 18 46 30 34 1c 70"
    "00 23 00 f8 01 3f 10 bd 13 b5 01 92 4f f4 f0 72 00 92 00 22 08 4c 0b 46 11 46 a0 47 04 46 40 b1"
    "06 4b 4c f2 10 01 98 47 05 4b 42 f2 02 01 20 46 98 47 20 46 02 b0 10 bd 21 5a 04 08 73 aa 03 08"
    "4b a1 03 08 17 4b 93 f8 8c 30 03 2b 27 d1 16 4a d3 7c 03 f0 03 03 02 2b 21 d0 92 f8 ef 30 01 2b"
    "1d d1 4f f0 00 52 d2 f8 50 06 c8 b1 0f 4b 99 69 d2 f8 50 26 91 42 12 d1 0d 4a d9 69 d2 f8 04 26"
    "91 42 0c d1 18 6a 58 b1 93 f8 4c 20 08 2a 06 d8 93 f8 4d 00 03 28 8c bf 00 20 01 20 70 47 00 20"
    "70 47 00 bf 00 03 00 20 00 05 00 20 00 fd 00 10 00 10 00 20 4f f0 00 53 93 f8 35 20 10 06 0e d4"
    "93 f8 31 20 11 07 0a d4 93 f8 36 30 9a 07 06 d4 04 4b 93 f8 9b 00 43 1e 58 42 58 41 70 47 01 20"
    "70 47 00 bf 00 05 00 20 02 78 0f 2a 03 46 0e d8 c2 78 02 f0 ff 00 5a b1 da 78 63 2a 07 d8 59 78"
    "d3 29 ca b2 05 d0 d8 2a 11 d0 d1 2a 07 d0 00 20 70 47 98 78 01 28 8c bf 00 20 01 20 70 47 9a 78"
    "02 f0 ff 00 00 2a f3 d0 98 78 64 28 f3 e7 9a 78 11 2a ec d9 f8 e7 10 b5 04 46 8c 42 08 46 06 d3"
    "94 42 04 d8 01 2b 03 d1 94 42 00 d0 60 1c 10 bd 8c 42 14 bf 04 f1 ff 30 10 46 f8 e7 f0 b5 91 b0"
    "07 46 0d 46 14 46 00 21 30 22 04 a8 1e 46 00 f0 cf fb 18 9b ad f8 00 50 43 f0 7f 43 02 93 bd f8"
    "5c 30 03 93 16 9b ad f8 02 40 01 3e 01 3b 1c 44 35 44 3b 69 ad f8 04 50 ad f8 06 40 6a 46 02 a9"
    "38 46 98 47 11 b0 f0 bd 70 b4 00 2b 03 9c bd f8 10 50 05 9e 07 dd 00 2c 05 dd cd e9 04 56 03 94"
    "70 bc ff f7 cb bf 70 bc 70 47 2d e9 ff 47 bd f8 30 90 4f f0 01 0a 4f f0 05 08 1f 46 0c 46 15 46"
    "cd e9 01 9a cd f8 00 80 1b 23 02 3a 0d 39 06 46 ff f7 b4 ff 57 b1 1b 23 00 93 cd e9 01 9a 43 46"
    "a5 f1 0d 02 a1 1e 30 46 ff f7 a8 ff 04 b0 bd e8 f0 87 00 00 10 b5 0a 30 00 f0 0f 00 04 4b 09 38"
    "98 47 bd e8 10 40 03 4b 4f f4 fa 70 18 47 00 bf 51 4c 01 08 15 51 02 08 2d e9 f0 47 d0 e9 00 32"
    "93 42 88 b0 04 46 1a d1 df f8 a8 82 d8 f8 20 20 93 42 14 d1 07 7a 07 f0 7f 07 21 2f 12 d1 a6 4a"
    "00 23 82 f8 d3 30 82 f8 d2 30 a2 f8 d0 30 82 f8 dc 30 82 f8 de 30 c8 f8 20 30 88 f8 4e 30 08 b0"
    "bd e8 f0 87 ff f7 de fe 06 46 00 28 f7 d0 ff f7 e7 fd 05 46 00 28 f2 d1 19 2f 40 f0 53 81 d8 f8"
    "20 30 26 69 b3 f9 16 40 df f8 50 82 07 46 04 f1 02 0a 41 f2 4b 39 a9 1c 2b 46 42 f2 04 12 58 f8"
    "04 5f 03 2f 08 bf 4a 46 07 20 cd e9 01 20 eb 1a 4e 22 00 92 04 3b 52 46 30 46 01 37 ff f7 64 ff"
    "05 2f e8 d1 83 4b 86 4a 93 f8 4c 30 d3 5c 85 4a d3 5c 8d f8 10 30 00 23 8d f8 11 30 7e 4b 93 f8"
    "dc 30 29 34 00 2b 61 d1 04 ab 01 93 4f f6 ff 73 00 93 22 46 7c 4b 24 21 30 46 ff f7 3f fe 76 4b"
    "93 f8 dc 30 00 2b 53 d1 72 4b 93 f8 4d 20 77 4b 53 f8 22 30 01 93 4f f6 ff 75 73 4b 00 95 22 46"
    "81 21 30 46 ff f7 2a fe 00 95 00 23 22 46 dc 21 30 46 ff f7 3a ff 00 95 01 23 22 46 4f f4 df 71"
    "30 46 ff f7 32 ff 63 4b 93 f8 4d 20 93 f8 4c 10 03 eb 81 03 13 44 01 2a 93 f8 28 50 88 bf 64 21"
    "ed b2 8c bf 69 43 29 46 05 a8 d7 b2 ff f7 25 fe 02 2f 34 bf 25 23 4b 23 03 70 57 4a 00 23 43 70"
    "92 f8 dc 30 00 2b 00 f0 9b 80 92 f8 dc 30 92 f8 d6 50 92 f8 d5 20 df b2 02 3b ed b2 d2 b2 05 2b"
    "60 d8 df e8 03 f0 35 2d 49 5f 07 20 50 4b 9c e7 50 4b af e7 48 4b 93 f8 de 20 01 2a 00 f0 83 80"
    "93 f8 de 10 4c 4a 4d 4b 02 29 08 bf 13 46 01 93 4f f6 ff 73 00 93 22 46 43 4b 40 f2 4d 11 30 46"
    "ff f7 cc fd 3b e7 3c 4b 93 f8 de 20 03 2a 6c d0 93 f8 de 10 42 4a 43 4b 04 29 08 bf 13 46 e6 e7"
    "d3 2a 64 d0 40 4b 41 49 d1 2a 08 bf 0b 46 de e7 31 4b 93 f8 d4 20 d3 b2 09 2a 94 bf 30 33 37 33"
    "db b2 42 f2 47 01 8d f8 16 30 00 23 ad f8 14 10 8d f8 17 30 05 ab ca e7 d3 2a 05 d1 34 4b 35 4a"
    "00 2d 08 bf 13 46 c2 e7 00 23 8d f8 1b 30 d8 2a 05 bf 64 23 5d 43 25 23 4b 23 8d f8 1a 30 0d f1"
    "1a 03 0a e0 00 23 01 2f 8d f8 1b 30 1f d1 1a 4b 93 f8 dd 50 01 35 0d f1 1b 03 0a 20 b5 fb f0 f1"
    "00 fb 11 52 30 32 9c 46 03 f8 01 2d 2a 46 09 2a 0d 46 f3 d8 01 2f 11 d0 05 2f 98 d1 54 22 20 21"
    "03 f8 01 1c 03 f8 02 2c ac f1 03 03 8f e7 05 2f cd d1 09 4b 93 f8 d7 50 ed b2 dc e7 53 22 ee e7"
    "00 2f bb d0 b6 e7 14 4b 81 e7 14 4b 7f e7 14 4b 7d e7 00 bf 00 fd 00 10 00 fc 00 10 54 0e 0e 08"
    "89 0e 0e 08 78 0e 0e 08 ac fc 05 08 44 0e 0e 08 c5 0d 0e 08 c2 0d 0e 08 d7 0d 0e 08 cc 0d 0e 08"
    "c7 0d 0e 08 dd 0d 0e 08 ee 0d 0e 08 e1 0d 0e 08 e5 0d 0e 08 b1 0d 0e 08 d1 0d 0e 08 f2 0d 0e 08"
    "e8 0d 0e 08 3b 1f 01 2b 3f f6 99 ae 4f f0 00 53 22 69 d3 f8 2c 3a 9a 42 7f f4 91 ae 00 2a 3f f4"
    "8e ae 98 f8 4f 30 03 f0 ff 05 00 2b 7f f4 87 ae b2 f9 08 30 12 89 b2 f5 f0 7f bf f4 80 ae b3 4c"
    "94 f8 4d 10 05 2f c9 b2 2f d1 48 3b 00 22 71 2b 84 f8 4e 20 3f f6 73 ae 94 f8 4c 30 ac 49 c9 5c"
    "ac 4b 93 f8 dc 00 83 f8 d3 20 83 f8 d2 20 a3 f8 d0 20 83 f8 dc 20 83 f8 de 20 00 f0 ff 02 68 b9"
    "01 20 83 f8 dc 00 83 f8 dd 20 93 f8 c1 20 02 f0 ff 04 12 b3 d3 f8 c0 20 c3 f8 d4 20 9b 4b 18 6a"
    "08 b0 bd e8 f0 47 ff f7 4b bc 9a 4a 92 f8 dc 00 00 f0 ff 07 00 28 00 f0 33 81 00 21 b9 2b 84 f8"
    "4e 10 18 d8 82 f8 d3 10 82 f8 d2 10 a2 f8 d0 10 82 f8 dc 10 82 f8 de 10 e0 e7 01 f1 0a 02 02 f0"
    "0f 02 83 f8 d4 20 d3 22 83 f8 d5 20 83 f8 d6 40 83 f8 d7 00 d2 e7 fd 2b 1f d9 b3 f5 ce 7f 34 bf"
    "00 23 01 23 83 4c 4f f0 00 52 d2 f8 8c 63 94 f8 dc 10 c8 b2 01 39 06 29 03 d8 94 f8 dd 20 03 2a"
    "0e d9 00 23 84 f8 d3 30 84 f8 d2 30 a4 f8 d0 30 84 f8 dc 30 84 f8 de 30 b0 e7 4f f0 ff 33 e1 e7"
    "94 f8 d3 20 00 27 84 f8 d3 70 d2 b2 84 f8 d2 70 a4 f8 d0 70 84 f8 de 70 43 b9 01 23 07 22 19 46"
    "ff f7 49 fd c0 b2 84 f8 dc 00 97 e7 05 29 00 f2 91 80 df e8 01 f0 03 20 2b 50 6d 78 65 4c 03 22"
    "94 f8 dd 00 00 21 ff f7 36 fd c0 b2 84 f8 dd 00 94 f8 dd 30 04 eb 83 03 93 f8 c1 30 00 2b 3f f4"
    "7d af 94 f8 dd 30 04 eb 83 04 5b 4b d4 f8 c0 20 c3 f8 d4 2c 72 e7 58 4c 0f 22 94 f8 d4 0c 00 21"
    "ff f7 19 fd c0 b2 84 f8 d4 0c 67 e7 52 4a 92 f8 d5 1c d3 29 11 d0 92 f8 d5 2c d1 2a 14 bf 02 20"
    "01 20 02 22 00 21 ff f7 06 fd 4b 4b 38 b9 d3 22 83 f8 d5 2c 83 f8 d6 5c 50 e7 00 20 f1 e7 01 28"
    "09 bf d1 22 d8 22 83 f8 d5 2c 32 25 1c bf 83 f8 d5 2c 2a 25 ee e7 40 4c 94 f8 d5 2c d3 2a 06 d1"
    "94 f8 d6 3c 83 f0 01 03 84 f8 d6 3c 36 e7 94 f8 d5 2c 94 f8 d6 0c d1 2a 08 bf 01 21 4f f0 64 02"
    "18 bf 12 21 ff f7 d7 fc c0 b2 84 f8 d6 0c 25 e7 31 4c 63 22 94 f8 d7 0c 01 21 ff f7 cc fc c0 b2"
    "84 f8 d7 0c 1a e7 01 33 2a 4b 18 bf 2a 49 93 f8 dd 20 18 bf d1 f8 d4 1c 03 eb 82 02 05 bf 00 21"
    "82 f8 c1 10 c2 f8 c0 10 02 22 18 bf 01 22 83 f8 de 20 03 e7 0a b9 01 33 02 d1 1e 4b 04 22 f6 e7"
    "1e 4d 13 46 05 eb 83 02 52 78 1a b1 15 f8 23 20 0f 2a 28 d8 01 33 04 2b f4 d1 16 4b 00 24 83 f8"
    "d3 40 83 f8 d2 40 a3 f8 d0 40 02 e0 01 34 04 2c 06 d0 05 eb 84 00 ff f7 67 fc 00 28 f6 d1 94 b1"
    "0c 4a 23 46 05 e0 02 eb 84 01 91 f8 c1 10 51 b9 01 34 04 2c f7 d1 db b2 26 f4 7f 06 82 f8 d3 30"
    "c2 f8 d8 60 ca e6 03 4b 03 22 c0 e7 00 fd 00 10 89 0e 0e 08 00 fc 00 10 00 f0 00 10 c0 fc 00 10"
    "a3 f1 fe 02 9d 2a 14 d8 ff f7 24 fc 00 28 7f f4 06 ad 94 f8 4e 30 00 2b 7f f4 01 ad 4f f0 00 53"
    "d3 f8 8c 33 23 f4 7f 03 63 62 01 23 84 f8 4e 30 f5 e4 47 2b 84 f8 4e 70 0c d8 94 f8 4c 30 09 22"
    "01 33 b3 fb f2 f2 02 eb c2 02 9b 1a db b2 84 f8 4c 30 93 e6 b9 2b 05 d8 01 31 01 f0 03 01 84 f8"
    "4d 10 8b e6 94 f8 4c 20 04 eb 82 02 0a 44 b3 f5 ce 7f 0c 4b 92 f8 28 20 5b 5c 38 bf 4f f0 ff 36"
    "32 44 9a 42 04 db 08 4b 5b 5c 93 42 a8 bf 13 46 06 4a 92 f8 4c 00 02 eb 80 02 0a 44 db b2 82 f8"
    "28 30 6b e6 70 0e 0e 08 6c 0e 0e 08 00 fd 00 10 00 23 c9 b2 93 42 00 d1 70 47 c1 54 01 33 f9 e7"
    "2d e9 0f 50 00 f0 80 f8 bd e8 0f 50 df f8 04 c0 60 47 00 00 55 dc 09 08 2d e9 0f 50 00 f0 08 f8"
    "bd e8 0f 50 df f8 04 c0 60 47 00 00 0d d4 0b 08 f8 b5 38 22 00 21 2b 48 ff f7 da ff 2a 48 20 22"
    "00 21 ff f7 d5 ff 29 4b 93 f8 8c 30 03 2b 47 d1 27 4a d3 7c 03 f0 03 03 02 2b 41 d0 92 f8 ef 30"
    "01 2b 3d d1 4f f0 00 53 d3 f8 50 36 00 2b 37 d0 20 4b d3 f8 04 26 9a b3 d3 f8 04 06 1e 4b 98 47"
    "11 28 2d d1 1d 4d 00 23 32 24 2a 20 38 21 05 eb 83 02 01 33 09 2b 82 f8 29 40 82 f8 2a 00 82 f8"
    "2b 10 f4 d1 13 4e 52 22 d6 f8 04 06 40 f2 b6 51 ff f7 1a fb 04 46 98 b1 00 23 11 49 11 4f 1a 46"
    "b8 47 20 b9 20 46 bd e8 f8 40 ff f7 4d ba 4f f0 00 53 d3 f8 50 36 ab 61 d6 f8 04 36 eb 61 2c 62"
    "f8 bd 00 bf 18 fd 00 10 c0 fc 00 10 00 03 00 20 00 05 00 20 00 10 00 20 9b b5 03 08 00 fd 00 10"
    "d9 03 0e 08 ad a0 03 08 2d e9 f0 41 6f 4b 93 f8 d3 30 00 2b 00 f0 95 80 4f f0 00 53 d3 f8 8c 43"
    "ff f7 00 fb a0 bb 00 20 68 4b 93 f8 d3 20 6a b3 20 b3 93 f8 dc 20 07 2a 20 d1 d3 f8 d8 30 24 f4"
    "7f 04 9c 42 1a d1 62 4e 00 23 06 eb 83 02 52 78 1a b1 16 f8 23 20 0f 2a 10 d8 01 33 04 2b f4 d1"
    "5a 4b 93 f8 d3 20 8a b1 93 f8 d3 20 04 2a 05 d8 93 f8 d2 10 93 f8 d3 20 91 42 17 d3 53 4b 00 22"
    "83 f8 d3 20 83 f8 d2 20 a3 f8 d0 20 bd e8 f0 81 50 4b 93 f8 4f 30 00 2b c5 d1 ff f7 fb fa 00 28"
    "c1 d1 ff f7 cd f9 80 f0 01 00 bd e7 b3 f8 d0 20 92 b2 92 b9 45 4c 94 f8 d2 50 ef b2 4f ea 85 08"
    "06 eb 85 05 28 46 ff f7 ff fa 78 b9 84 f8 d3 00 84 f8 d2 00 a4 f8 d0 00 d8 e7 b3 f8 d0 20 01 3a"
    "92 b2 a3 f8 d0 20 00 2a e4 d0 cf e7 94 f8 d2 30 01 33 db b2 84 f8 d2 30 94 f8 d3 20 93 42 15 bf"
    "a0 44 00 23 98 f8 c3 30 84 f8 d3 30 1d bf 03 eb 83 03 03 eb 83 03 9b 00 84 f8 d2 30 a4 f8 d0 30"
    "2c 4c 01 23 84 f8 4f 30 16 f8 27 00 69 78 aa 78 06 30 00 f0 0f 00 ff f7 5d fb 00 23 84 f8 4f 30"
    "a4 e7 24 4c 94 f8 4e 30 00 2b 9f d0 94 f8 4f 30 03 f0 ff 02 00 2b 99 d1 84 f8 4e 20 ff f7 62 fa"
    "00 28 93 d0 4f f0 00 53 62 6a d3 f8 8c 33 23 f4 7f 03 9a 42 8a d1 ff f7 8d fa 00 28 86 d1 ff f7"
    "5f f9 05 46 00 28 81 d1 94 f8 4c 30 94 f8 4d 10 11 4f de b2 04 eb 83 03 0b 44 c8 b2 93 f8 28 30"
    "79 5c 99 42 da b2 3f f6 71 af 0c 4b 1b 5c 93 42 ff f4 6c af 01 23 84 f8 4f 30 09 4b 19 5c 09 4b"
    "98 5d ff f7 17 fb 84 f8 4f 50 5f e7 00 fc 00 10 c0 fc 00 10 00 fd 00 10 70 0e 0e 08 6c 0e 0e 08"
    "74 0e 0e 08 89 0e 0e 08 2b 00 e5 85 b3 e9 97 ad 00 4f 46 46 00 54 54 4c 20 2d 2d 00 4f 44 00 31"
    "2f 00 53 54 45 50 00 53 54 4f 50 00 53 41 56 45 00 53 41 56 45 44 00 45 4d 50 54 59 00 52 55 4e"
    "00 44 49 4d 00 4f 4e 00 50 4f 57 45 52 00 43 43 54 00 43 48 45 43 4b 00 4f 4b 00 54 54 4c 00 e6"
    "89 8b e5 8a a8 00 e5 8f 98 e7 84 a6 00 5a 4f 4f 4d 00 e8 87 aa e5 8a a8 00 e9 80 a0 e5 9e 8b e7"
    "81 af 00 4c 45 44 00 e8 b7 9f e9 9a 8f 00 50 52 4f 50 00 46 4c 41 53 48 00 4f 4c 44 00 e7 a1 ae"
    "e5 ae 9a 00 23 0e 0e 08 e1 0d 0e 08 ee 0d 0e 08 33 0e 0e 08 00 00 00 00 48 00 00 00 ba 00 00 00"
    "fe 00 00 00 9c 01 00 00 e0 01 00 00 01 64 64 64 00 01 12 12 d3 d1 d8 c3 41 42 43 44 45 46 30 31"
    "32 33 34 35 36 37 38 39 00 00 01 02 03 04 05 07 08 09 00 00 00 00 00 00 00 00 00 00 00 00 00 00"
    "ff 00 02 04 00 00 00 00 03 00 00 00 03 00 00 00 58 00 00 00 63 00 00 00 61 00 00 00 03 00 00 00"
    "3a 00 00 00 63 00 00 00 9b 00 00 00 03 00 00 00 f5 00 00 00 63 00 00 00 90 01 00 00 03 00 00 00"
    "4c 00 00 00 63 00 00 00"
)

VARIANTS = {
    "v100c": (
        {
            "gr_deferred": 0x080e0ac0,
            "gr_mount": 0x080e0ad8,
        },
        "20c8d848deab4a46eb3d7ddaccb08339d8b89f7053083c5eb4e4cd249efcc017",
        bytes.fromhex(
            "78 f9 5f 84 45 90 83 e4 07 1f 70 3f d7 07 47 3f f7 e8 69 48 3f 37 71 15 f1 fd dc de 84 d1 7e ee"
            "40 f6 73 55 23 58 38 d4 57 32 73 fc 9f 8f da cf 0d 46 ea e7 be 46 ea e7 fa c0 fb b9 3e 48 fd 5c"
            "06 9a f4 73 67 8e f6 73 a9 d4 cf e5 c2 e8 e7 7e 75 60 e4 b0 f5 1f ed e7 8e f6 73 87 57 3f d7 e0"
            "2f f5 fa b9 1a a3 fd dc d1 7e ee 68 3f 77 d8 f6 73 6f 52 d4 cf 0d 46 ea e7 be 46 ea e7 fa c0 fb"
            "b9 0c e0 7e 2e 03 b8 9f 2b 40 74 3f 97 81 cd ff cb 9a 44 62 fa b9 3e e0 7e 2e 03 de 7e ae ff 16"
            "44 3f 37 71 fe 68 3f 77 b4 9f 3b da cf c5 d7 cf 05 00 5d 6f 45 15"
        ),
    ),
    "v100n": (
        {
            "gr_deferred": 0x080e0ac8,
            "gr_mount": 0x080e0ae0,
        },
        "a14c6bc4484e63517c9093ccd1f78096656a98208f0fab1bbc01bdcba1967b1a",
        bytes.fromhex(
            "78 f9 5f 84 45 90 83 e4 07 01 70 3f 57 00 47 3f f7 e3 61 48 3f b7 77 11 66 3f d7 1a 47 3f 77 6f"
            "c4 f0 ee e7 2e 19 e4 fd dc bb 01 2c 1c c1 c0 3e ae f6 0c 66 0e 09 6f 50 2f 82 59 5b f3 a2 38 b8"
            "24 84 94 e3 4a 17 44 80 bc f5 48 7d 5d 01 60 5f 57 00 dc d7 15 00 f7 75 f9 c0 7d dd 23 aa 44 f7"
            "75 59 48 eb ef 46 8e f6 77 69 d6 df 35 74 66 e4 48 74 a7 76 7f f7 16 bc bf fb 78 10 f5 77 ad 89"
            "ee ef aa 51 a9 bf ab 38 00 fd dd 13 23 b6 bf 9b 02 2c 6b 67 02 71 07 10 6b 7c 62 e5 00 f5 7f af"
            "02 eb d4 4b 40 fc 1c 88 ef 40 fb bd 6f 81 f8 1f 10 7f 04 e2 af 40 7c 10 da f7 65 02 aa ff 81 a5"
            "bf fb c6 72 f0 f5 77 dd e9 d0 df f5 19 ed ef 8e f8 fe ee 4c 92 fb bb 3e 03 de df 6d 00 ba b9 06"
            "6f 7f b7 05 a5 5f 7b f1 22 a1 fe ae 0e b8 bf ab 0d ef ef 6a 41 5b 4a 9e 17 35 90 5a 4a 4e 17 d4"
            "a0 2d 25 58 9f 57 00 dc e7 55 04 f6 79 8f a8 82 fa bc 47 58 e5 a1 7d 5e 39 02 7d 5e 11 70 9f f7"
            "08 2b a4 cf 2b 02 ed f3 0a 79 0a a1 f5 79 dd 77 c1 6c 02 f5 79 8f 98 62 ed f3 b2 20 fa bd d5 6b"
            "20 fd de 87 c0 7e 6f ef 74 5c fd 5e 1f 60 bf f7 c7 af 81 ea f7 7e 87 f6 7b 8f 12 d1 ef fd 4d e7"
            "7e 6f 24 51 fd de 28 94 7e af 0f 52 bf b7 13 da ef 0d a7 42 bf 57 18 4b bf 17 96 f6 5b a0 75 e1"
            "60 ee f7 82 fa ba 1f a1 75 b1 f3 20 ed f7 02 00 11 0a 4c 08"
        ),
    ),
    "v100f": (
        {
            "gr_deferred": 0x080e0ac8,
            "gr_mount": 0x080e0ae0,
        },
        "3b6e6901a5f2850584e7c6a3ff45c41711f6a796658c0f47c6abb27cce3225fd",
        bytes.fromhex(
            "78 f9 5f 84 45 90 83 e4 07 06 70 3f 97 01 47 3f 77 e1 19 48 3f d7 16 4b 3f d7 1a 47 3f 37 77 98"
            "f7 73 97 0c f2 7e ee d2 48 16 0e 66 60 3f f7 36 b0 0c 94 00 96 3d 36 c0 52 5c f3 22 a8 c7 7b d8"
            "00 52 8e 2b 5d 10 01 f2 e6 23 f5 75 19 80 7d 5d 01 70 5f 97 01 dc d7 e5 03 f7 75 b7 a8 12 dd d7"
            "65 21 ad bf eb 3d da df a5 59 7f f7 a6 1f 23 c7 d4 00 6a f7 77 6f c1 fb bb 8f 07 51 7f d7 9a e8"
            "fe ae 1a 95 fa bb 8a 03 d0 df 3d 31 62 fb bb 29 c0 b2 76 26 10 77 00 b1 cc 5f 56 0e 50 ff f7 2a"
            "b0 4e bd 04 c4 cf 81 f8 0e b4 df fb 16 88 ff 01 f1 47 20 fe 0a c4 07 a1 7d 5f 26 a0 fa 1f 58 fa"
            "bb 77 2c 07 5f 7f d7 9d 0e fd 5d 9b d1 fe ee 88 ef ef ce 24 b9 bf 6b 33 e0 fd dd 06 a0 9b 6b f0"
            "f6 77 5b 50 fa b5 47 09 f6 77 75 c0 fd 5d 6d 78 7f 57 0b da 52 f2 bc a8 81 d4 52 72 ba a0 06 6d"
            "29 c1 fa bc 0c e0 3e af 22 b0 cf bb 45 15 d4 e7 dd c2 2a 0f ed f3 ca 11 e8 f3 8a 80 fb bc 5b 58"
            "21 7d 5e 11 68 9f 57 c8 53 08 ad cf eb be 0b 66 13 a8 cf bb c5 14 6b 9f 97 05 d1 ef d5 86 f6 7b"
            "1f 02 fb bd b6 38 fb bd 36 c0 7e ef 8f 5f 03 d5 ef fd 0e ed f7 1e 25 a2 df fb 9b ce fd de 48 a2"
            "fa bd 51 28 fd 5e 1b a4 7e 6f 27 b4 df 1b 4e 85 7e af 30 96 7e 2f 2c ed b7 40 eb c2 c1 dc ef 05"
            "f5 75 3f 42 eb 62 e7 41 da ef 05 00 c7 95 4a 67"
        ),
    ),
    "v100o": (
        {
            "gr_deferred": 0x080e0ac0,
            "gr_mount": 0x080e0ad8,
        },
        "68402b85e91ee8cf63f7f22fb56aa343a8a6b8c153b02fedb525b5c6188b85ad",
        bytes.fromhex(
            "78 f9 5f 84 45 90 83 e4 07 1f 70 3f d7 07 47 3f 77 e9 41 48 3f d7 71 01 f1 fd dc c2 b0 d1 7e ee"
            "40 f6 73 13 fd 58 38 d8 e7 33 73 dc 9f 8a da cf 0d ae 46 f4 73 5f 23 f5 73 7d e0 fd 5c 1f a4 7e"
            "2e 03 4d fa b9 53 47 fb b9 34 eb e7 9a ba 30 72 e4 ba 8e f6 73 47 fb b9 c3 ab 9f 7b e3 3d f5 fa"
            "b9 1a a3 fd dc d1 7e ee 68 3f 77 d8 f6 73 1b cf 53 d2 cf 85 b5 90 1c a1 2d 24 58 3f d7 07 de cf"
            "65 00 f7 73 19 48 ec e7 32 10 dd cf f5 01 f7 73 19 f0 f6 73 f5 57 21 fa b9 8e 53 47 fb b9 a3 fd"
            "dc d1 7e 2e be 7e 2e 00 d8 8e 43 a7"
        ),
    ),
}
