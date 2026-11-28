; The sector device of the FAT32 code (vendor/sdcard6502 libfat32.s) on a
; disk image of the KIM-1 programmable memory card: its emulation of the
; MTU K-1013 floppy disk controller (a uPD765 with DMA), which keeps .imd
; disk images on the card's own SD card.
;
; Provides what libfat32.s wants of libsd.s:
;   zp_sd_address        (ignored: sectors always go to fat32_workspace)
;   zp_sd_currentsector  the sector (LBA, 4 bytes)
;   sd_init              find the disk (C=1 if there is none)
;   sd_readsector        sector zp_sd_currentsector to fat32_workspace
;   sd_writesector       fat32_workspace to sector zp_sd_currentsector
; each returning C=1 on an error.
;
; The disk: drive 0, FDC_CYLS cylinders of FDC_HEADS heads of FDC_SPT
; sectors of 512 bytes, MFM, sector IDs 0..FDC_SPT-1 (the card counts
; sectors from 0); LBA = (cylinder * FDC_HEADS + head) * FDC_SPT + sector.
; arch/kim1/disk.py makes such disks.
;
; The card puts the controller in an 8 KB "system" block (FDC_BLOCK): its
; registers at the top ($1FE8-$1FEF) and the DMA buffer anywhere in it, on
; a 64-byte boundary.  The block must be RAM in the card's memory map.
; The controller is polled (its interrupt is not used).

FDC_BLOCK = $C000
FDC_HSR   = FDC_BLOCK + $1FE8       ; write: bit 0 DMA direction (1: to memory)
FDC_DAR   = FDC_BLOCK + $1FEA       ; DMA address: system block, offset / 64
FDC_MSR   = FDC_BLOCK + $1FEE       ; main status: RQM, DIO
FDC_UDR   = FDC_BLOCK + $1FEF       ; data

FDC_CYLS  = 80
FDC_HEADS = 2
FDC_SPT   = 32
FDC_DRIVE = 0

MSR_RQM   = $80
MSR_DIO   = $40

.assert (fat32_workspace & $3f) = 0, error, "DMA buffer must be on a 64-byte boundary"
.assert fat32_workspace >= FDC_BLOCK && fat32_workspace + 512 <= FDC_HSR, error, "DMA buffer must be in the FDC block, below its registers"

FDC_DARVAL = $80 | ((fat32_workspace - FDC_BLOCK) >> 6)

.segment "ZEROPAGE"
zp_sd_address:          .res 2
zp_sd_currentsector:    .res 4

.segment "BSS"
fdc_cyl:        .res 1          ; cylinder the drive is on ($ff: unknown)
fdc_res:        .res 7          ; result bytes (ST0 ST1 ST2 C H R N)
fdc_tmo:        .res 1          ; timeout counter (outer loop)
fdc_want:       .res 1          ; fdc_wait: the MSR direction wanted
fdc_cmd:        .res 9          ; READ/WRITE DATA command bytes
fdc_dir:        .res 1          ; DMA direction for it

.segment "FDC"

; ---------------------------------------------------------------------------
; Talking to the uPD765: each byte waits for RQM with the right direction.
; Up to about 4 s (the card reads its SD card; a write is synced).

.proc fdc_wait
  ; A = the MSR direction wanted (0: to the controller, MSR_DIO: from it).
  ; C=1 on a timeout.  Keeps X and Y.
  sta fdc_want
  txa
  pha
  tya
  pha
  lda #3
  sta fdc_tmo
  ldx #0
  ldy #0
loop:
  lda FDC_MSR
  and #MSR_RQM | MSR_DIO
  eor #MSR_RQM
  cmp fdc_want
  beq ok
  dex
  bne loop
  dey
  bne loop
  dec fdc_tmo
  bne loop
  pla
  tay
  pla
  tax
  sec
  rts
ok:
  pla
  tay
  pla
  tax
  clc
  rts
.endproc

.proc fdc_out
  ; send A; C=1 on a timeout
  pha
  lda #0
  jsr fdc_wait
  pla
  bcs done
  sta FDC_UDR
done:
  rts
.endproc

.proc fdc_in
  ; A = the next result byte; C=1 on a timeout
  lda #MSR_DIO
  jsr fdc_wait
  bcs done
  lda FDC_UDR
done:
  rts
.endproc

.proc fdc_results
  ; read X result bytes into fdc_res
  ldy #0
loop:
  jsr fdc_in
  bcs done
  sta fdc_res,y
  iny
  dex
  bne loop
  clc
done:
  rts
.endproc

.proc fdc_seekto
  ; move to cylinder A (RECALIBRATE for 0, else SEEK), then SENSE
  ; INTERRUPT STATUS; C=1 if it did not get there
  pha
  cmp #0
  bne seek
  lda #$07                      ; RECALIBRATE
  jsr fdc_out
  bcs fail
  lda #FDC_DRIVE
  jsr fdc_out
  bcs fail
  bcc sense
seek:
  lda #$0f                      ; SEEK
  jsr fdc_out
  bcs fail
  lda #FDC_DRIVE
  jsr fdc_out
  bcs fail
  pla
  pha
  jsr fdc_out
  bcs fail
sense:
  lda #$08                      ; SENSE INTERRUPT STATUS
  jsr fdc_out
  bcs fail
  ldx #2
  jsr fdc_results
  bcs fail
  lda fdc_res                   ; ST0: normal termination, seek end
  and #$f0
  cmp #$20
  bne fail
  pla
  cmp fdc_res+1                 ; PCN
  bne fail1
  sta fdc_cyl
  clc
  rts
fail:
  pla
fail1:
  lda #$ff
  sta fdc_cyl
  sec
  rts
.endproc

; ---------------------------------------------------------------------------

.proc sd_init
  lda #$03                      ; SPECIFY (step rate etc.; the card ignores it)
  jsr fdc_out
  bcs done
  lda #$df
  jsr fdc_out
  bcs done
  lda #$02
  jsr fdc_out
  bcs done
  lda #0                        ; to cylinder 0: fails without a disk
  jsr fdc_seekto
done:
  rts
.endproc

.proc sd_readsector
  lda #$46                      ; READ DATA, MFM
  ldx #1                        ; DMA: disk to memory
  bne fdc_transfer
.endproc

.proc sd_writesector
  lda #$45                      ; WRITE DATA, MFM
  ldx #0                        ; DMA: memory to disk
  ; fall through
.endproc

.proc fdc_transfer
  ; A = the command, X = the DMA direction
  sta fdc_cmd
  stx fdc_dir
  ; LBA -> cylinder, head, sector (the LBA must be below 65536)
  lda zp_sd_currentsector+2
  ora zp_sd_currentsector+3
  jne error
  lda zp_sd_currentsector
  and #FDC_SPT-1
  sta fdc_cmd+4                 ; R
  sta fdc_cmd+6                 ; EOT: just this sector
  lda zp_sd_currentsector+1     ; track = LBA / FDC_SPT (32)
  sta fdc_cmd+2
  lda zp_sd_currentsector
  ldx #5
div:
  lsr fdc_cmd+2
  ror a
  dex
  bne div
  lsr fdc_cmd+2                 ; cylinder = track / 2, head = track & 1
  ror a
  ldx #0
  bcc head0
  inx
head0:
  stx fdc_cmd+3                 ; H
  ldx fdc_cmd+2
  jne error
  cmp #FDC_CYLS
  jcs error
  sta fdc_cmd+2                 ; C
  lda fdc_cmd+3
  asl a
  asl a
  ora #FDC_DRIVE
  sta fdc_cmd+1                 ; HD, drive
  lda #2
  sta fdc_cmd+5                 ; N: 512 bytes
  lda #$1b
  sta fdc_cmd+7                 ; GPL
  lda #$ff
  sta fdc_cmd+8                 ; DTL
  ; on the right cylinder?
  lda fdc_cmd+2
  cmp fdc_cyl
  beq there
  jsr fdc_seekto
  jcs error
there:
  lda #FDC_DARVAL
  sta FDC_DAR
  lda fdc_dir
  sta FDC_HSR
  ldx #0
send:
  lda fdc_cmd,x
  jsr fdc_out
  jcs error
  inx
  cpx #9
  bne send
  ldx #7
  jsr fdc_results
  jcs error
  ; Done if it ended on the sector EOT: ST0 normal, or abnormal with
  ; only ST1 EN (no terminal count); no other error bits
  lda fdc_res
  and #$98                      ; invalid command, equipment check, not ready
  jne error
  lda fdc_res+1
  and #$7f
  ora fdc_res+2
  jne error
  clc
  rts
error:
  lda #$ff                      ; seek again next time
  sta fdc_cyl
  sec
  rts
.endproc
