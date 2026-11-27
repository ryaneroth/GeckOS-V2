; SD card / FAT32 access for GeckOS on the KIM-1.
;
; Assembled with ca65 into a fixed block at $E000 in the GeckOS ROM, so
; GeckOS (assembled with xa) can call it through the jump table below.
; Wraps the sdcard6502 driver (vendor/sdcard6502); the routines are the
; ones used and tested by the NetHack port.
;
; Memory (see ../kim1def.i65):
;   $AC-$EB      zeropage: driver pointers and FAT32 variables, and the
;                driver's fixed sd_read_bits at $AF
;   $0400-$05FF  this block's variables, plus the driver's fixed scratch
;                at $04F0-$04F5 (libsd) and $05F6-$05F9 (libfat32)
;   $1200-$13FF  sector buffer (fat32_workspace, page aligned)
;
; Calling convention: pointers in A (low) and X (high).  Routines that
; return a status give A=0 on success and A<>0 on failure; test A itself
; (cmp #0), as the flags reflect X on return.

.setcpu "6502"

zp_sd_address = $B0
zp_sd_currentsector = $B2
zp_fat32_variables = $B6
fat32_workspace = $1200

.segment "JUMPS"
        jmp     _nh_sd_init             ; $E000 init card, mount FAT32
        jmp     _nh_sd_open_file        ; $E003 open 8.3 name (11 bytes)
        jmp     _nh_sd_read_byte        ; $E006 A=byte X=0, or X=$FF at end
        jmp     _nh_sd_file_size        ; $E009 copy 4-byte size to (A/X)
        jmp     _nh_sd_create_file      ; $E00C create/replace file
        jmp     _nh_sd_write_sector     ; $E00F write 512 bytes from (A/X)
        jmp     _nh_sd_finish_write     ; $E012 set length from 4 bytes at (A/X)
        jmp     _nh_sd_delete_file      ; $E015 delete 8.3 name
        jmp     kimsd_dir_open          ; $E018 start listing the root dir
        jmp     kimsd_dir_next          ; $E01B copy next 32-byte entry to (A/X)
        jmp     kimsd_read              ; $E01E read a block of the open file

.segment "CODE"

_nh_sd_init:
        lda     sd_initialized
        bne     @ready
        lda     #0
        sta     sd_generation
        sta     sd_generation+1
        ; Port A only.  The driver's via_init would also make all of port B
        ; outputs, and PB7 carries the $1700 6530's timer interrupt to IRQ
        ; (application connector A-15 jumpered to E-4): as an output it
        ; would cut off, or hold down, GeckOS's scheduler interrupt.  The
        ; driver does not use port B.
        lda     #PORTA_OUTPUTPINS
        sta     DDRA
        jsr     sd_init
        bcs     @failed
        lda     #0
        sta     sd_stream_enabled
        jsr     fat32_init
        bcs     @failed
        lda     #1
        sta     sd_initialized
@ready:
        lda     #0
        ldx     #0
        rts
@failed:
        lda     #1
        ldx     #0
        rts

_nh_sd_open_file:
        sta     fat32_filenamepointer
        stx     fat32_filenamepointer+1
        jsr     sd_bump_generation
        jsr     fat32_openroot
        ldx     fat32_filenamepointer
        ldy     fat32_filenamepointer+1
        jsr     fat32_finddirent
        bcs     @not_found
        ldy     #28
        lda     (zp_sd_address),y
        sta     sd_file_size
        iny
        lda     (zp_sd_address),y
        sta     sd_file_size+1
        iny
        lda     (zp_sd_address),y
        sta     sd_file_size+2
        iny
        lda     (zp_sd_address),y
        sta     sd_file_size+3
        jsr     fat32_opendirent
        jsr     fat32_readnextsector
        bcs     @not_found
        lda     #0
        ldx     #0
        rts
@not_found:
        lda     #1
        ldx     #0
        rts

_nh_sd_read_byte:
        jsr     fat32_file_readbyte
        bcs     @eof
        ldx     #0
        rts
@eof:
        lda     #$FF
        ldx     #$FF
        rts

_nh_sd_file_size:
        sta     fat32_filenamepointer
        stx     fat32_filenamepointer+1
        ldy     #0
@copy_size:
        lda     sd_file_size,y
        sta     (fat32_filenamepointer),y
        iny
        cpy     #4
        bne     @copy_size
        rts

_nh_sd_create_file:
        sta     fat32_filenamepointer
        stx     fat32_filenamepointer+1
        ldy     #0
@copy_filename:
        lda     (fat32_filenamepointer),y
        sta     sd_filename,y
        iny
        cpy     #11
        bne     @copy_filename
        lda     #<sd_filename
        sta     fat32_filenamepointer
        lda     #>sd_filename
        sta     fat32_filenamepointer+1
        jsr     sd_bump_generation
        jsr     fat32_openroot
        ldx     fat32_filenamepointer
        ldy     fat32_filenamepointer+1
        jsr     fat32_finddirent
        bcs     @allocate
        jsr     fat32_deletefile
        bcs     @failed
@allocate:
        lda     #0
        sta     fat32_lastsector
        sta     fat32_lastsector+1
        sta     fat32_lastsector+2
        sta     fat32_lastsector+3
        lda     #1
        sta     fat32_bytesremaining
        lda     #0
        sta     fat32_bytesremaining+1
        sta     fat32_bytesremaining+2
        sta     fat32_bytesremaining+3
        jsr     fat32_allocatefile
        bcc     :+
        jmp     @failed
:
        jsr     fat32_openroot
        lda     #0
        sta     fat32_bytesremaining
        sta     fat32_bytesremaining+1
        sta     fat32_bytesremaining+2
        sta     fat32_bytesremaining+3
        jsr     fat32_writedirent
        bcs     @failed
        lda     #0
        sta     sd_file_size
        sta     sd_file_size+1
        sta     sd_file_size+2
        sta     sd_file_size+3
        lda     #0
        ldx     #0
        clc
        rts
@failed:
        lda     #1
        ldx     #0
        sec
        rts

_nh_sd_write_sector:
        sta     fat32_address
        stx     fat32_address+1
        jsr     sd_bump_generation
        lda     fat32_pendingsectors
        bne     @write
        jsr     sd_extend_file
        bcs     @write_failed
@write:
        jsr     fat32_writenextsector
        bcs     @write_failed
        lda     #0
        ldx     #0
        clc
        rts
@write_failed:
        lda     #1
        ldx     #0
        sec
        rts

sd_extend_file:
        lda     fat32_lastcluster
        sta     sd_old_cluster
        lda     fat32_lastcluster+1
        sta     sd_old_cluster+1
        lda     fat32_lastcluster+2
        sta     sd_old_cluster+2
        lda     fat32_lastcluster+3
        sta     sd_old_cluster+3
        lda     #1
        sta     fat32_bytesremaining
        lda     #0
        sta     fat32_bytesremaining+1
        sta     fat32_bytesremaining+2
        sta     fat32_bytesremaining+3
        jsr     fat32_allocatefile
        bcc     :+
        jmp     @failed
:
        lda     fat32_filecluster
        sta     sd_new_cluster
        lda     fat32_filecluster+1
        sta     sd_new_cluster+1
        lda     fat32_filecluster+2
        sta     sd_new_cluster+2
        lda     fat32_filecluster+3
        sta     sd_new_cluster+3

        lda     sd_old_cluster
        sta     fat32_nextcluster
        lda     sd_old_cluster+1
        sta     fat32_nextcluster+1
        lda     sd_old_cluster+2
        sta     fat32_nextcluster+2
        lda     sd_old_cluster+3
        sta     fat32_nextcluster+3
        sec
        jsr     fat32_seekcluster
        tya
        pha
        lda     sd_new_cluster
        sta     (zp_sd_address),y
        iny
        lda     sd_new_cluster+1
        sta     (zp_sd_address),y
        iny
        lda     sd_new_cluster+2
        sta     (zp_sd_address),y
        iny
        lda     sd_new_cluster+3
        and     #$0f
        sta     (zp_sd_address),y
        pla
        tay
        jsr     fat32_updatefat
        bcc     :+
        jmp     @failed
:

        lda     sd_new_cluster
        sta     fat32_lastcluster
        lda     sd_new_cluster+1
        sta     fat32_lastcluster+1
        lda     sd_new_cluster+2
        sta     fat32_lastcluster+2
        lda     sd_new_cluster+3
        sta     fat32_lastcluster+3
        sta     fat32_nextcluster+3
        lda     sd_new_cluster
        sta     fat32_nextcluster
        lda     sd_new_cluster+1
        sta     fat32_nextcluster+1
        lda     sd_new_cluster+2
        sta     fat32_nextcluster+2
        lda     sd_new_cluster+3
        sta     fat32_nextcluster+3
        clc
        jsr     fat32_seekcluster
        clc
        rts
@failed:
        sec
        rts

_nh_sd_finish_write:
        sta     fat32_filenamepointer
        stx     fat32_filenamepointer+1
        jsr     sd_bump_generation
        ldy     #0
@copy_size:
        lda     (fat32_filenamepointer),y
        sta     fat32_bytesremaining,y
        iny
        cpy     #4
        bne     @copy_size
        jsr     fat32_openroot
        ldx     #<sd_filename
        ldy     #>sd_filename
        jsr     fat32_finddirent
        bcs     @finish_failed
        ldy     #28
        lda     fat32_bytesremaining
        sta     (zp_sd_address),y
        iny
        lda     fat32_bytesremaining+1
        sta     (zp_sd_address),y
        iny
        lda     fat32_bytesremaining+2
        sta     (zp_sd_address),y
        iny
        lda     fat32_bytesremaining+3
        sta     (zp_sd_address),y
        jsr     fat32_writecurrentsector
        lda     #0
        ldx     #0
        clc
        rts
@finish_failed:
        lda     #1
        ldx     #0
        sec
        rts

_nh_sd_delete_file:
        sta     fat32_filenamepointer
        stx     fat32_filenamepointer+1
        jsr     sd_bump_generation
        jsr     fat32_openroot
        ldx     fat32_filenamepointer
        ldy     fat32_filenamepointer+1
        jsr     fat32_finddirent
        bcs     @delete_failed
        jsr     fat32_deletefile
        bcs     @delete_failed
        lda     #0
        ldx     #0
        clc
        rts
@delete_failed:
        lda     #1
        ldx     #0
        sec
        rts

_nh_sd_generation:
        lda     sd_generation
        ldx     sd_generation+1
        rts

_nh_sd_touch:
        jsr     sd_bump_generation
        lda     #0
        ldx     #0
        rts

sd_bump_generation:
        inc     sd_generation
        bne     :+
        inc     sd_generation+1
:
        rts

.include "vendor/sdcard6502/src/hwconfig.s"
.include "vendor/sdcard6502/src/libsd.s"
.include "vendor/sdcard6502/src/libfat32.s"

; kimsd_read: read up to N bytes of the open file into memory.  (A/X)
; points to {buffer address (low, high), N (1-255)}.  Returns A = bytes
; read (C=0); at the end of the file A=0 and C=1.  Copies straight from
; the sector buffer, as much as the request, the rest of the sector and
; the rest of the file allow, and updates the position once per call.

kimsd_read:
        sta     kimsd_dest
        stx     kimsd_dest+1
        ldy     #2
        lda     (kimsd_dest),y
        sta     kimsd_n
        dey
        lda     (kimsd_dest),y
        pha
        dey
        lda     (kimsd_dest),y
        sta     kimsd_dest
        pla
        sta     kimsd_dest+1
        ; nothing left in the file?
        lda     fat32_bytesremaining
        ora     fat32_bytesremaining+1
        ora     fat32_bytesremaining+2
        ora     fat32_bytesremaining+3
        beq     @eof
        ; need the next sector? (as fat32_file_readbyte)
        lda     zp_sd_address+1
        cmp     #>(fat32_readbuffer+$200)
        bcc     @have
        lda     #<fat32_readbuffer
        sta     fat32_address
        lda     #>fat32_readbuffer
        sta     fat32_address+1
        jsr     fat32_readnextsector
        bcs     @eof
@have:
        ; N = min(N, bytes left in this sector)
        sec
        lda     #<(fat32_readbuffer+$200)
        sbc     zp_sd_address
        sta     kimsd_t
        lda     #>(fat32_readbuffer+$200)
        sbc     zp_sd_address+1
        bne     @n1                     ; 256 or more left
        lda     kimsd_t
        cmp     kimsd_n
        bcs     @n1
        sta     kimsd_n
@n1:
        ; N = min(N, bytes left in the file)
        lda     fat32_bytesremaining+3
        ora     fat32_bytesremaining+2
        ora     fat32_bytesremaining+1
        bne     @n2
        lda     fat32_bytesremaining
        cmp     kimsd_n
        bcs     @n2
        sta     kimsd_n
@n2:
        ldy     #0
@copy:
        lda     (zp_sd_address),y
        sta     (kimsd_dest),y
        iny
        cpy     kimsd_n
        bne     @copy
        ; advance the sector pointer and the bytes-remaining count
        tya
        clc
        adc     zp_sd_address
        sta     zp_sd_address
        bcc     :+
        inc     zp_sd_address+1
:
        sec
        lda     fat32_bytesremaining
        sbc     kimsd_n
        sta     fat32_bytesremaining
        lda     fat32_bytesremaining+1
        sbc     #0
        sta     fat32_bytesremaining+1
        lda     fat32_bytesremaining+2
        sbc     #0
        sta     fat32_bytesremaining+2
        lda     fat32_bytesremaining+3
        sbc     #0
        sta     fat32_bytesremaining+3
        lda     kimsd_n
        ldx     #0
        clc
        rts
@eof:
        lda     #0
        ldx     #0
        sec
        rts

; Directory listing.  kimsd_dir_open starts at the root directory;
; kimsd_dir_next copies the next file entry (32 bytes, FAT layout) to
; the buffer at (A/X), skipping deleted and long-name entries, and
; returns C=1 when there are no more.

kimsd_dir_open:
        jsr     sd_bump_generation
        jsr     fat32_openroot
        lda     #0
        ldx     #0
        clc
        rts

kimsd_dir_next:
        sta     kimsd_dest
        stx     kimsd_dest+1
        jsr     fat32_readdirent
        bcs     @end
        ldy     #31
@copy:
        lda     (zp_sd_address),y
        sta     (kimsd_dest),y
        dey
        bpl     @copy
        lda     #0
        ldx     #0
        clc
        rts
@end:
        lda     #1
        ldx     #0
        sec
        rts

.segment "BSS"
sd_file_size:
        .res    4
sd_generation:
        .res    2
sd_old_cluster:
        .res    4
sd_new_cluster:
        .res    4
sd_filename:
        .res    11
sd_initialized:
        .res    1
kimsd_n:
        .res    1
kimsd_t:
        .res    1

.segment "ZEROPAGE"
kimsd_dest:
        .res    2
