
# GeckOS for the KIM-1: a 24 KB ROM image for $A000.
#
# The GeckOS part is assembled relocatable with xa, its text segment placed
# at $A000 and data/bss/zeropage in RAM.  Only the text segment goes into
# the ROM: the kernel and ROM programs do not rely on initialised data (the
# build checks that the data segment is all zero).  The SD card / FAT32
# block (sd/kimsd.s, the sdcard6502 driver) is assembled with ca65 for
# $DC00 and appended, so the image is GeckOS padded to $DC00 + SD block.
# All of it must end below $FC00: on a KIM-1, $FC00-$FFFF is the monitor
# ROM again (K7), for the 6502 vectors; and below $FBF0, where the memory
# card can put its network port (KIMNET).

TRG=rom.bin

XAINPUT=../../include,..,../..
XA=XAINPUT=${XAINPUT} xa -k -XMASM
FILE=file65
RELOC=reloc65

ROMBASE=40960		# $A000
DATABASE=1536		# $0600 (see kim1def.i65 for the memory map)
ZEROBASE=8
SDBASE=56320		# $DC00

all: ${TRG}

${TRG}: geckos.bin sd/kimsd.bin
	@test $$(wc -c < geckos.bin) -le $$((${SDBASE} - ${ROMBASE})) || \
		{ echo "GeckOS part overlaps the SD block at \$$DC00"; exit 1; }
	python3 -c "import sys; g=open('geckos.bin','rb').read(); s=open('sd/kimsd.bin','rb').read(); \
		open('${TRG}','wb').write(g + b'\xff' * (${SDBASE} - ${ROMBASE} - len(g)) + s)"
	@echo "ROM image: $$(wc -c < ${TRG}) bytes of 23536, up to \$$FBEF (GeckOS $$(wc -c < geckos.bin), SD $$(wc -c < sd/kimsd.bin))"

geckos.bin: rom.a65 kim1def.i65 config.i65 fssd.a65 kernel/*.a65 devices/*.a65 \
		../../kernel/*.a65 ../../lib6502/*.a65 ../../apps/lmon/*.a65 ../../sysapps/fs/*.a65
	${XA} -I../../include -I../.. -R rom.a65 -o rom.o65 -l rom.lab
	${FILE} rom.o65
	# data segment at DATABASE, bss right after it
	DLEN=$$(${FILE} rom.o65 | sed -n 's/.*data segment.*\[\$$\([0-9a-f]*\) bytes\].*/\1/p'); \
	${RELOC} -bt ${ROMBASE} -bd ${DATABASE} -bb $$((${DATABASE} + 0x$$DLEN)) \
		-bz ${ZEROBASE} -o rom-reloc.o65 rom.o65
	${FILE} rom-reloc.o65
	@BEND=$$(${FILE} rom-reloc.o65 | sed -n 's/.*bss  segment @ \$$[0-9a-f]* - \$$\([0-9a-f]*\).*/\1/p'); \
	test $$((0x$$BEND)) -le $$((0x1200)) || { echo "kernel data/bss runs into the SD buffer at \$$1200"; exit 1; }
	${RELOC} -xd -o data.bin rom-reloc.o65
	@python3 -c "import sys; d=open('data.bin','rb').read(); \
		sys.exit('data segment has initial values; the ROM image would lose them') if any(d) else None"
	${RELOC} -xt -o geckos.bin rom-reloc.o65

sd/kimsd.bin: sd/kimsd.s sd/kimsd.cfg ../../vendor/sdcard6502/src/*.s
	cd ../.. && ca65 -I . -o arch/kim1/sd/kimsd.o arch/kim1/sd/kimsd.s
	ld65 -C sd/kimsd.cfg -m sd/kimsd.map -o $@ sd/kimsd.o

clean:
	rm -f ${TRG} geckos.bin rom.lab rom.o65 rom-reloc.o65 data.bin \
		sd/kimsd.o sd/kimsd.bin sd/kimsd.map card.img memcard.uf2
	rm -rf card

# Programs for the SD card (copy card/* to the card's root directory).
# lsh and lmon are built without their own echo: as with the KIM-1
# monitor, the terminal echoes what is typed.  lsh runs commands from the
# root directory wherever the current directory is (LSH_ROOTCMD).
CARDAPPS=card/lsh card/ls card/rm card/mv card/cat card/more card/wc card/hexdump \
	card/ps card/kill card/lsmem card/lmon card/mkdir card/rmdir \
	card/slipd card/slipmind card/slipfsd card/slipwwwd card/sliprshd \
	card/telnet card/tlogin card/httpd

card: ${CARDAPPS}

card/lsh: ../../apps/lsh/lsh.a65
	@mkdir -p card
	cd ../../apps/lsh && xa -XCA65 -I../../include -R -LOSA2KERNEL -LLIB6502 \
		-DLSH_NOECHO -DLSH_ROOTCMD lsh.a65 -o ../../arch/kim1/card/lsh

card/lmon: ../../apps/lmon/lmon.a65
	@mkdir -p card
	cd ../../apps/lmon && xa -I../../include -I../.. -R -LLIB6502 -LOSA2KERNEL \
		-DMON_NOECHO lmon.a65 -o ../../arch/kim1/card/lmon

# The SLIP TCP/IP daemons (sysapps/slipd), with the options of its Makefile:
# slipd everything but the FSTCP client, slipmind lib6502 sockets only,
# slipfsd the FSTCP file server client only, slipwwwd the web server only,
# sliprshd remote login only.  Loaded from the card when wanted, e.g.
# "slipd a:ser2 &".  Built with no address of their own (MY_IP 0.0.0.0), so
# they take the destination of the first packet they receive - the memory
# card passes on only packets for the KIM-1's address; "-i a.b.c.d" sets it.
SLIPSRC = $(wildcard ../../sysapps/slipd/*.a65) ../../sysapps/slipd/sltcp.def
SLIPXA = cd ../../sysapps/slipd && XAINPUT=../../include xa -k -R -LOSA2KERNEL -LLIB6502 \
	-DRSHNAME='"b:tlogin"' -DMY_IP=0,0,0,0 
card/slipd: ${SLIPSRC}
	@mkdir -p card
	${SLIPXA} main.a65 -o ../../arch/kim1/card/slipd
card/slipmind: ${SLIPSRC}
	@mkdir -p card
	${SLIPXA} -DNO_WWW -DNO_FSTCP -DNO_TEST -DNO_RSH main.a65 -o ../../arch/kim1/card/slipmind
card/slipfsd: ${SLIPSRC}
	@mkdir -p card
	${SLIPXA} -DNO_WWW -DNO_TEST -DNO_RSH -DNO_LIBIP main.a65 -o ../../arch/kim1/card/slipfsd
card/slipwwwd: ${SLIPSRC}
	@mkdir -p card
	${SLIPXA} -DNO_FSTCP -DNO_TEST -DNO_RSH -DNO_LIBIP main.a65 -o ../../arch/kim1/card/slipwwwd
card/sliprshd: ${SLIPSRC}
	@mkdir -p card
	${SLIPXA} -DNO_WWW -DNO_FSTCP -DNO_TEST -DNO_LIBIP main.a65 -o ../../arch/kim1/card/sliprshd

# Network programs (apps/inet): telnet (client), tlogin (login for telnet
# sessions into slipd; it runs b:lsh, and slipd runs b:tlogin), httpd (lib6502 web server; upstream says it does
# not work yet - slipd/slipwwwd have their own).
card/%: ../../apps/inet/%.a65
	@mkdir -p card
	cd ../../apps/inet && xa -k -I../../include -R -LLIB6502 \
		-DTLOGIN_SHELL='"b:lsh"' $*.a65 -o ../../arch/kim1/card/$*

card/%: ../../sysapps/%.a65
	@mkdir -p card
	cd ../../sysapps && xa -I../include -R -XCA65 -LLIB6502 -LOSA2KERNEL $*.a65 -o ../arch/kim1/card/$*

card/%: ../../apps/file/%.a65
	@mkdir -p card
	cd ../../apps/file && xa -I../../include -R -LLIB6502 $*.a65 -o ../../arch/kim1/card/$*

card/%: ../../apps/filter/%.a65
	@mkdir -p card
	cd ../../apps/filter && xa -I../../include -R -LLIB6502 $*.a65 -o ../../arch/kim1/card/$*

# A FAT32 card image with the programs, for the emulator.
card.img: card
	python3 test/make_card.py $@ card/*

.PHONY: card

# The KIM-1 programmable memory card (memcard/geckos.yaml): "make memcard
# IP=<card address>" loads GeckOS and the memory map into the card over
# Wi-Fi; "make memcard.uf2" makes a file to flash into the Pico so the card
# starts with them.  MEMCFG is the card's memcfg tool.
MEMCFG ?= ../../../kim-1-programmable-memory-card/tools/memcfg

memcard: memcard/geckos.yaml ${TRG}
	@test -n "${IP}" || { echo "usage: make memcard IP=<card address>"; exit 1; }
	${MEMCFG} config ${IP} -i memcard/geckos.yaml

memcard.uf2: memcard/geckos.yaml ${TRG}
	${MEMCFG} setup -m memcard/geckos.yaml -o $@

.PHONY: memcard
