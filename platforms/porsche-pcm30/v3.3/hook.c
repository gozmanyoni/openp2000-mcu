/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright (C) 2026 Thomas Hack
 *
 * Car data for the P2000 in a Porsche PCM 3.0 with PDK: an extension for the vendor's MCU application v3.3 (build 6).
 * It passes on the messages of the car's bus that Linux asks for, as they are, over the serial link there already is.
 * LISTEN ONLY: it never sends on the car's bus and never touches the CAN controller's mode; the only CAN registers
 * written are those of the receive filter, by the vendor's own routine, in a place the vendor leaves free: while Linux asks,
 * it lets in every message with an 11 bit id, and hear() picks. v3.3 ignores the ids it does not know.
 * Until Linux asks, and again when the time it asked for is over, the filter is the vendor's.
 *
 * Buttons of the steering wheel, 0x512. The PCM hears them by itself, nothing here can prevent that. But v3.3 hears them
 * too, and the programmable one (first byte 01, marked with a diamond) makes it switch the screen between the PCM and this
 * box. If Linux names a button (16/C2, 16/C3), v3.3 does not get to see it. What it does is then up to Linux, which gets
 * the press in 16/42 like any other message. When Linux stops asking, all is as in v3.3 again within 10 s.
 * Every change of these buttons is told, one in each 16/42, however short the press was and however busy the serial line.
 * Always, once Linux has reported itself (13/59) and while the screen shows this box: the wheel's Back (first byte 04) is
 * the PCM's Back, key code 06, and the wheel's right knob (third byte) is the PCM's own knob: up 03, down 04, pressed 05.
 * v3.3 still sees Back and ends a camera view with it.
 *
 * The messages and their format (2) are from Yoni Gozman's hook.c for the BMW CIC; docs/PROTOCOL.md has them.
 *
 * Linux -> MCU  16/C1  format, entries in all, first entry here, then for each: key (4), interval (1), mask (1), value (1)
 *                      key: an 11 bit id; interval in 0.1 s
 * Linux -> MCU  16/C0  format, for how many seconds (0 stops it)
 * Linux -> MCU  16/C2  format, rules in all, first rule here, then for each: key (4), 80, mask (1), 0: buttons in 0x512's first byte
 * Linux -> MCU  16/C3  format, for how many seconds, 10 at most (0 stops it)
 * MCU -> Linux  16/41  what this application can do, once after each 13/59
 * MCU -> Linux  16/42  format, then for each: key (4), age in s (1), length (1), bytes */
#include <stdint.h>
typedef struct { uint32_t id, ext; uint8_t ide, rtr, dlc, d[8], fmi; } frame_t;            /* as the vendor's interrupt has it */
typedef struct { uint16_t idhigh, idlow, maskhigh, masklow, fifo; uint8_t bank, mode, scale, on; } filter_t;
/* The vendor's routines; tools/build.sh gives the linker the addresses behind the @, so that they are called directly. */
void stock_rx(frame_t*);                               /* @0800a0f8 */
void stock_init(void);                                 /* @0800a888 */
void stock_100ms(void);                                /* @0800feac */
void stock_cmd(uint8_t*,int);                          /* @080061c0 */
int stock_send(const uint8_t*);                        /* @08006108 */
uint32_t stock_xor(uint8_t*,uint32_t);                 /* @080060e8 */
void stock_key(uint8_t);                               /* @0800535c, 13/21 pressed and let go, by v3.3's own numbers (enum below); it calls this from the CAN interrupt too */
void stock_filter(filter_t*);                          /* @0800ae06 */
#define TX_BUSY (*(volatile uint8_t*)(0x200026c4+0xfc))
#define STATUS  ((volatile uint8_t*)0x20000010)
#define READY   STATUS[0]
#define OURS    STATUS[2]                               /* the screen shows this box, not the PCM */
#define WHEEL   (*(volatile uint8_t*)0x200024fc)       /* 0x512's first byte, as v3.3 had it last */
#define VARIANT (*(volatile uint8_t*)0x200024f5)       /* 2: PCM 3.0 with PDK, the only one with that bank free */
#define BANKS_ON (*(volatile uint32_t*)0x4000661c)     /* only read here */
#define LOCK    __asm__ volatile("cpsid i":::"memory")
#define UNLOCK  __asm__ volatile("cpsie i":::"memory")
enum { FORMAT=2, MINOR=1, BUILD=6, SLOTS=32, RULES=8, HOLD=0x80, LONGEST=10, BANK=5, WHEEL_ID=0x512, QUEUE=16,
  SWITCH=1, WHEEL_BACK=4,                              /* in 0x512's first byte: v3.3 switches the screen; Back */
  PAYLOAD=57,                                          /* the vendor's send buffer has 64 bytes, 7 are the frame's own */
  AGAIN=50 };                                          /* what does not come any more is told again this often, in 0.1 s */
enum { LEFT=0x06, RIGHT=0x07, PUSH=0x0c, BACK=0x0d };              /* go out as 03, 04, 05, 06 */
/* The first seven bytes are as they come in 16/C1, so the key is the other way round than a number here. */
typedef struct { uint32_t key; uint8_t every, mask, value, len, seen, fresh, d[8]; uint32_t age, since; } slot_t;   /* in 0.1 s: since it was heard, since it was told */
/* hide: for how long, in 0.1 s, buttons are kept from v3.3. hold: which; next: those of a list that is not whole yet.
 * was: 0x512's first byte as the car had it last. Of it, held: the presses v3.3 does not see; theirs: those that began while
 * the screen showed the PCM. Both go by the start of a press, so that one is never cut in two.
 * change: what the first byte became, for Linux, from out to in; last: the newest of it.
 * slot: one more than a list can have, for the mark behind its end (list()). */
typedef struct { uint16_t left; uint8_t n, hello, turn, hide, hold, next, was, held, theirs, knob, last, in, out, change[QUEUE];
  uint8_t m[3+PAYLOAD]; slot_t slot[SLOTS+1]; } state_t;
#define S (*(state_t*)0x20004000)                      /* above the vendor's stack, whose top is 0x20003e88 */
_Static_assert(sizeof(state_t)<=0x800,"the tests fill only so much of it with rubbish");
_Static_assert(sizeof(frame_t)==20&&sizeof(filter_t)==14,"the vendor's layout");

static __attribute__((noinline)) uint8_t *copy(uint8_t *to,const uint8_t *from,unsigned n){ while(n--) *to++=*from++; return to; }

__attribute__((used,section(".h.init"))) void hook_init(void){          /* before the interrupts are on */
  for(volatile uint32_t *p=(volatile uint32_t*)&S;p<(volatile uint32_t*)(&S+1);) *p++=0;
  stock_init(); }

/* In the CAN interrupt, before the vendor's handler, which ignores ids it does not know. */
static inline void hear(frame_t *f){
  unsigned n=f->dlc, id=f->id; if(!S.left||f->ide||f->rtr||n>8||id>0x7ff) return;
  uint32_t key=__builtin_bswap32(id);
  for(slot_t *s=S.slot,*e=s+S.n;s<e;s++){
    if(s->key!=key || (s->mask && (!n || (f->d[0]&s->mask)!=s->value))) continue;
    copy(s->d,f->d,8);
    s->len=n; s->age=0; s->seen=s->fresh=1; } }
__attribute__((used,section(".h.rx"))) void hook_rx(frame_t *f){
  if(f->id!=WHEEL_ID||!f->dlc){ hear(f); stock_rx(f); return; }
  unsigned v=f->d[0], begun=v&~S.was, ready=READY==1, ours=OURS; S.was=v;
  if(!ours) S.theirs|=begun;
  /* The switch of the screen is kept from v3.3 also while the PCM is shown: there the button is the PCM's alone. */
  if(S.hide&&ready) S.held|=begun&S.hold&(ours?0xff:SWITCH);
  S.theirs&=v; S.held&=v;
  unsigned told=S.hide?v&~S.theirs:v;                  /* a press meant for the PCM is not one for Linux */
  if(told!=S.last){ if((uint8_t)(S.in-S.out)<QUEUE) S.in++; S.change[S.in%QUEUE]=S.last=told; }     /* full: the newest counts */
  f->d[0]=told; hear(f);
  f->d[0]=v&~S.held;
  if(ready){
    unsigned b=f->d[0], k=f->dlc>2?f->d[2]:0, was=S.knob, key=0, n=1; S.knob=k;
    if(b!=WHEEL&&b==WHEEL_BACK) key=BACK;
    if(!key&&k!=was){
      if(k==1) key=PUSH;
      else if(k>>2){ key=k&2?RIGHT:LEFT; n=k>>3?2:1; } }   /* more than one step in a message: 0e was seen on the other knob */
    if(key&&ours) while(n--) stock_key(key); }
  stock_rx(f); }

/* The vendor's set-up uses banks 0 to 4 and clears all when it runs again, so this looks each time. */
static void filter(void){
  unsigned on=S.left!=0;
  if(VARIANT!=2 || (BANKS_ON>>BANK&1)==on) return;
  filter_t f={ 0, 0, 0, 6, 0, BANK, 0, 1, on };        /* any id, but no 29 bit id and no request */
  stock_filter(&f); }

/* every 100 ms in the main loop; at most one message to Linux each time */
__attribute__((used,section(".h.main"))) void hook_main(void){
  stock_100ms();
  LOCK; if(S.left) S.left--; if(S.hide) S.hide--;
  for(slot_t *s=S.slot;s<S.slot+SLOTS;s++){ s->age++; s->since++; } UNLOCK;
  filter();
  if(READY!=1||!S.left) S.out=S.in;                    /* nobody there to be told: an old press is none later */
  if(READY!=1||TX_BUSY) return;                        /* never wait for the serial line */
  uint8_t *m=S.m, *p=m+4;
  if(S.hello){ static const uint8_t h[]={0x16,0x41,21,FORMAT,MINOR,BUILD>>8,BUILD&255,SLOTS,1,0,1,'p','o','r','s','c','h','e','-','p','c','m','3','0'};
    S.hello=0; stock_send(h); return; }
  if(!S.left) return;
  unsigned k=S.turn;                                   /* where the last message was full, the next one goes on */
  for(int i=S.n;i--;k++){ if(k>=S.n) k=0; slot_t *s=&S.slot[k];
    if(!s->seen || s->since<(s->fresh?s->every:AGAIN)) continue;
    if(p+6+8>m+3+PAYLOAD) break;
    LOCK; p=copy(p,(uint8_t*)s,4); unsigned age=s->age/10; *p++=age>255?255:age; *p++=s->len;
    uint8_t *d=p; p=copy(p,s->d,s->len); s->fresh=0; s->since=0;
    if(s->key==__builtin_bswap32(WHEEL_ID)){ if(S.out!=S.in) S.out++; *d=S.change[S.out%QUEUE]; s->fresh=S.out!=S.in; }
    UNLOCK; }
  S.turn=k;
  if(p==m+4) return;
  m[0]=0x16; m[1]=0x42; m[2]=p-m-3; m[3]=FORMAT; stock_send(m); }

/* b: the payload, n: its length, which hook_cmd() has checked; what is not right drops the message.
 * A new entry may be 0x512, and what the wheel did before Linux asked for it is not to be told: then the queue is emptied.
 * The same list again, as Linux sends it every few seconds, leaves the queue alone. What is behind the end is no entry any
 * more: with the first of it marked, a longer list later has a new one. */
static void list(uint8_t *b,unsigned n){
  unsigned all=b[1], first=b[2]; uint8_t *e=b+n;
  if(all>SLOTS || first+(n-3)/7>all) return;
  for(uint8_t *q=b+3;q<e;q+=7) if(__builtin_bswap32(*(uint32_t*)q)>0x7ff) return;
  LOCK;
  uint8_t *q=b+3;
  for(slot_t *s=S.slot+first;q<e;s++){ uint8_t *to=(uint8_t*)s; int other=0; s->every=q[4];   /* another interval is not another message */
    for(int i=0;i<7;i++){ other|=to[i]^*q; to[i]=*q++; }
    if(other){ s->seen=s->fresh=0; s->since=255; S.out=S.in; } }
  S.n=all; S.slot[all].key=0; UNLOCK; }

/* Buttons to keep from v3.3: only in 0x512's first byte, and not Back, which ends a camera view. As in list(), one that is
 * not right drops the message; and the old ones count until the last part of a list is here. */
static void rules(uint8_t *b,unsigned n){
  unsigned all=b[1], first=b[2], end=first+(n-3)/7, bits=first?S.next:0;
  if(all>RULES || end>all) return;
  for(uint8_t *q=b+3;q<b+n;q+=7){
    if(__builtin_bswap32(*(uint32_t*)q)!=WHEEL_ID || q[4]!=HOLD || !q[5] || q[5]&WHEEL_BACK || q[6]) return;
    bits|=q[5]; }
  S.next=bits; if(end==all) S.hold=bits; }

__attribute__((used,section(".h.cmd"))) void hook_cmd(uint8_t *b,int n){
  if(n>=7 && n==b[4]+7 && b[n-1]==0xaf && (uint8_t)stock_xor(b,n-2)==b[n-2]){
    unsigned cmd=b[3]-0xc0;
    if(b[2]==0x16 && cmd<=3){                          /* ours, understood or not */
      if(b[4]<2||b[5]!=FORMAT) return;
      if(cmd==1||cmd==2){
        if(b[4]<3||(b[4]-3)%7) return;                 /* only whole entries */
        if(cmd==1) list(b+5,b[4]); else rules(b+5,b[4]); }
      else if(b[4]==2){
        if(!cmd) S.left=b[6]*10;
        else if(b[6]<=LONGEST) S.hide=b[6]*10; }
      return; }
    if(b[2]==0x13 && b[3]==0x59) S.hello=1; }
  stock_cmd(b,n); }
