# Hardware reports

2026-12-02, N64P-9 preview ROM on an EverDrive 64 on a real N64: boots and runs; the star field draws; bright stars look square; star colour is not noticeable.

## Loading a ROM

ROMs load from an EverDrive 64 X7 flash cart. UNFLoader does USB ROM upload and debug printf to the X7; the fallback is copying ROMs to the SD card.

## Console and memory

The console is a Nintendo 64. Every planned feature fits within the base 4 MB of RAM. An Expansion Pak adds 8 MB; the plan records it as an upgrade path at build-order step 7 (more cached art, hi-res mode, richer effects), an upgrade, not a requirement.

## Clock

The N64 has no clock. The EverDrive 64 X7 may carry an RTC, and libdragon support for the cartridge RTC is unconfirmed. In the ROM, Start opens a set-time screen; the RTC is polled once per second; and a build-time UTC offset is set through the rom/Makefile UTC_OFFSET knob.
