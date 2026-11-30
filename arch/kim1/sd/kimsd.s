; SD card / FAT32 access for GeckOS on the KIM-1.
;
; Assembled with ca65 into a fixed block at $DC00 in the GeckOS ROM, so
; GeckOS (assembled with xa) can call it through the jump table below.
; Wraps the sdcard6502 driver (vendor/sdcard6502: libsd.s, libfat32.s).
;
; Assembled with -D FDC instead (sd/kimfdc.cfg: a block at $DC00-$FBDF with
; the jump table at $E000), the FAT32 code works on a disk image of the
; KIM-1 programmable memory card's floppy controller (libfdc.s) instead of
; an SD card on the 6530's port A.
;
; Arguments go in KIMSD_ARGS ($05F0, see ../kim1def.i65):
;   +0  handle   address of a FAT32_FILESIZE (30) byte file handle
;   +2  ptr1     path, or buffer
;   +4  ptr2     second path (rename), or 32-byte entry buffer (stat)
;   +6  len      byte count (read, write), 2 bytes
;   +8  pos      position (seek) or result (free), 4 bytes
;   +12 mode     open mode (FAT32_READ etc.)
; Every call returns A = 0 and C=0 for success, or C=1 and A = the
; driver's error code; read and write return the count in len.
;
; Memory (see ../kim1def.i65):
;   $AC-$EB      zero page (the driver's pointers)
;   $0400-$05EF  the driver's variables
;   $05F0-$05FF  KIMSD_ARGS
;   $1200-$13FF  sector cache (fat32_workspace, page aligned)
;                (FDC: $DC00-$DDFF, the controller's DMA buffer)

.setcpu "6502"

.ifdef FDC
fat32_workspace = $DC00
.else
fat32_workspace = $1200
.endif

.segment "JUMPS"
        jmp     kimsd_init              ; $DC00 init card, mount FAT32
        jmp     kimsd_open              ; $DC03
        jmp     kimsd_read              ; $DC06
        jmp     kimsd_write             ; $DC09
        jmp     kimsd_close             ; $DC0C
        jmp     kimsd_seek              ; $DC0F
        jmp     kimsd_delete            ; $DC12
        jmp     kimsd_rename            ; $DC15
        jmp     kimsd_mkdir             ; $DC18
        jmp     kimsd_rmdir             ; $DC1B
        jmp     kimsd_opendir           ; $DC1E
        jmp     kimsd_readdir           ; $DC21 next entry (32 bytes) to ptr1
        jmp     kimsd_stat              ; $DC24 entry to ptr2
        jmp     kimsd_free              ; $DC27 free clusters to pos
        jmp     kimsd_sync              ; $DC2A
        jmp     kimsd_info              ; $DC2D A = sectors per cluster

.segment "ARGS"
a_handle:       .res 2
a_ptr1:         .res 2
a_ptr2:         .res 2
a_len:          .res 2
a_pos:          .res 4
a_mode:         .res 1
                .res 3

.segment "CODE"

kimsd_init:
.ifndef FDC
        ; Port A only.  The driver does not use port B, whose PB7 carries
        ; the $1700 6530's timer interrupt to IRQ (application connector
        ; A-15 jumpered to E-4): as an output it would cut off, or hold
        ; down, GeckOS's scheduler interrupt.
        lda     #PORTA_OUTPUTPINS
        sta     DDRA
.endif
        jsr     sd_init
        lda     #FAT32_ERR_IO
        bcs     done
        jsr     fat32_init
done:
        rts

kimsd_info:
        lda     fat32_sectorspercluster
        clc
        rts

; Copy the arguments in, call the routine, copy the results out.
.macro CALL routine
        jsr     args
        jsr     routine
        jmp     results
.endmacro

kimsd_open:
        jsr     args
        ldy     a_mode
        jsr     fat32_open
        jmp     results
kimsd_read:     CALL fat32_read
kimsd_write:    CALL fat32_write
kimsd_close:    CALL fat32_close
kimsd_seek:     CALL fat32_seek
kimsd_delete:   CALL fat32_delete
kimsd_rename:   CALL fat32_rename
kimsd_mkdir:    CALL fat32_mkdir
kimsd_rmdir:    CALL fat32_rmdir
kimsd_opendir:  CALL fat32_opendir
kimsd_readdir:  CALL fat32_readdir
kimsd_stat:     CALL fat32_stat
kimsd_free:     CALL fat32_free
kimsd_sync:     CALL fat32_sync

args:
        ; ptr1, ptr2, len, pos in; A/X = the handle
        ldx     #3
:       lda     a_pos,x
        sta     fat32_pos,x
        dex
        bpl     :-
        lda     a_ptr1
        sta     fat32_ptr1
        lda     a_ptr1+1
        sta     fat32_ptr1+1
        lda     a_ptr2
        sta     fat32_ptr2
        lda     a_ptr2+1
        sta     fat32_ptr2+1
        lda     a_len
        sta     fat32_len
        lda     a_len+1
        sta     fat32_len+1
        lda     a_handle
        ldx     a_handle+1
        rts

results:
        ; len and pos out, keeping A and C
        php
        pha
        lda     fat32_len
        sta     a_len
        lda     fat32_len+1
        sta     a_len+1
        ldx     #3
:       lda     fat32_pos,x
        sta     a_pos,x
        dex
        bpl     :-
        pla
        plp
        rts

.ifndef FDC
.include "vendor/sdcard6502/src/hwconfig.s"
.include "vendor/sdcard6502/src/libsd.s"
.endif
.include "vendor/sdcard6502/src/libfat32.s"
.ifdef FDC
.include "arch/kim1/sd/libfdc.s"        ; (after libfat32.s: its long branches)
.endif
