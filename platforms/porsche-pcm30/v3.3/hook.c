/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright (C) 2026 Thomas Hack
 *
 * Car data for the P2000 in a Porsche PCM 3.0 with PDK: an extension for the vendor's MCU application v3.3 (build 3).
 * It passes on the messages of the car's bus that Linux asks for, as they are, over the serial link there already is.
 * LISTEN ONLY: it never sends on the car's bus and never touches the CAN controller's mode; the only CAN registers
 * written are those of the receive filter, by the vendor's own routine, in places the vendor leaves free.
 * Until Linux asks, and again when the time it asked for is over, the filter is the vendor's.
 *
 * Since build 2 the diamond on the steering wheel (0x512, first byte 01) is "next track", key code 09, as v3.3 reports the
 * PCM's own button: only while our picture is shown. v3.3 itself would switch between our picture and the PCM's; it does
 * not get to see the diamond any more once Linux has reported itself (13/59), before that nothing changes.
 * Since build 3 also, under the same conditions: the wheel's Back (first byte 04) is Back, key code 06, and the wheel's right
 * knob (third byte) is the PCM's own knob: up 03, down 04, pressed 05. v3.3 still sees Back and ends a camera view with it.
 *
 * The idea and the format (2) of 16/41, 16/42, 16/C0 and 16/C1 are from Yoni Gozman's hook.c for the BMW CIC;
 * docs/PROTOCOL.md has the format. 16/4E is only here, for recordings. Builds 1 and 2 also had 16/4F, a list of the ids
 * heard; it made room for the knob.
 *
 * Linux -> MCU  16/C1  format, entries in all, first entry here, then for each: key (4), interval (1), mask (1), value (1)
 *                      key: an 11 bit id, or FFFFFFFF, which is taken but gives nothing any more;
 *                      interval in 0.1 s, 0: every change too, in 16/4E
 * Linux -> MCU  16/C0  format, for how many seconds (0 stops it)
 * MCU -> Linux  16/41  what this application can do, once after each 13/59
 * MCU -> Linux  16/42  format, then for each: key (4), age in s (1), length (1), bytes
 * MCU -> Linux  16/4E  format, changes lost since the start (1), then for each change: id (2), length (1), bytes */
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
#define OURS    STATUS[2]                               /* our picture is shown */
#define WHEEL   (*(volatile uint8_t*)0x200024fc)       /* 0x512's first byte, as v3.3 had it last */
#define VARIANT (*(volatile uint8_t*)0x200024f5)       /* 2: PCM 3.0 with PDK, the only one with these banks free */
#define BANKS_ON (*(volatile uint32_t*)0x4000661c)     /* only read here */
#define LOCK    __asm__ volatile("cpsid i":::"memory")
#define UNLOCK  __asm__ volatile("cpsie i":::"memory")
#define ALL 0xffffffffu
enum { FORMAT=2, MINOR=0, BUILD=3, SLOTS=9, DIAMOND=0x81, BANK=5, CHANGES=16,
  PAYLOAD=57,                                          /* the vendor's send buffer has 64 bytes, 7 are the frame's own */
  AGAIN=50 };                                          /* what does not come any more is told again this often, in 0.1 s */
enum { LEFT=0x06, RIGHT=0x07, PUSH=0x0c, BACK=0x0d, NEXT=0x10 };   /* go out as 03, 04, 05, 06, 09 */
/* The first seven bytes are as they come in 16/C1, so the key is the other way round than a number here. */
typedef struct { uint32_t key; uint8_t every, mask, value, len, seen, fresh, d[8]; uint32_t age, since; } slot_t;   /* in 0.1 s: since it was heard, since it was told */
typedef struct { uint16_t id; uint8_t len, d[8]; } change_t;
typedef struct { uint16_t left; uint8_t n, dirty, hello, turn, phase, lost; volatile uint8_t in, out;
  uint8_t m[3+PAYLOAD]; slot_t slot[SLOTS]; change_t change[CHANGES]; uint8_t knob; } state_t;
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
    int other=!s->seen||s->len!=n;
    for(unsigned i=0;i<n;i++) other|=s->d[i]^f->d[i];
    copy(s->d,f->d,8);
    s->len=n; s->age=0; s->seen=s->fresh=1;
    if(other&&!s->every){
      if((uint8_t)(S.in-S.out)>=CHANGES){ if(S.lost<255) S.lost++; continue; }
      change_t *c=&S.change[S.in%CHANGES]; c->id=id; c->len=n; copy(c->d,f->d,8);
      S.in++; } } }
__attribute__((used,section(".h.rx"))) void hook_rx(frame_t *f){
  hear(f);
  if(f->id==0x512&&READY==1){
    if(f->d[0]==1) f->d[0]=DIAMOND;                    /* v3.3 gets a value it ignores, and remembers it: so only once each */
    unsigned b=f->d[0], k=f->dlc>2?f->d[2]:0, was=S.knob, key=0, n=1; S.knob=k;
    if(b!=WHEEL) key=b==DIAMOND?NEXT:b==4?BACK:0;
    if(!key&&k!=was){
      if(k==1) key=PUSH;
      else if(k>>2){ key=k&2?RIGHT:LEFT; n=k>>3?2:1; } }   /* more than one step in a message: 0e was seen on the other knob */
    if(key&&OURS) while(n--) stock_key(key); }
  stock_rx(f); }

/* The vendor's set-up uses banks 0 to 4 and clears all when it runs again; ours are 5 to 13, one for each entry. */
static void filters(void){
  if(VARIANT!=2) return;
  unsigned n=S.left?S.n:0;
  if(!S.dirty && (BANKS_ON>>BANK&((1u<<SLOTS)-1))==(1u<<n)-1) return;
  S.dirty=0;
  for(unsigned i=0;i<SLOTS;i++){                       /* exactly this id, no 29 bit id, no request; or everything */
    uint32_t key=S.slot[i].key, mask=key==ALL?0:~0u;
    filter_t f={ __builtin_bswap32(key)<<5&mask, 0, mask, mask<<1, 0, BANK+i, 0, 1, i<n };
    stock_filter(&f); } }

static uint8_t *two(uint8_t *p,unsigned v){ *p++=v>>8; *p++=v; return p; }

/* every 100 ms in the main loop; at most one message to Linux each time */
__attribute__((used,section(".h.main"))) void hook_main(void){
  stock_100ms();
  LOCK; if(S.left) S.left--;
  for(slot_t *s=S.slot;s<S.slot+SLOTS;s++){ s->age++; s->since++; } UNLOCK;
  filters();
  if(READY!=1||TX_BUSY) return;                        /* never wait for the serial line */
  uint8_t *m=S.m, *p=m+4; int cmd;
  if(S.hello){ static const uint8_t h[]={0x16,0x41,21,FORMAT,MINOR,BUILD>>8,BUILD&255,SLOTS,1,0x80,0,'p','o','r','s','c','h','e','-','p','c','m','3','0'};
    S.hello=0; stock_send(h); return; }
  if(++S.phase&1 && S.in!=S.out){                      /* every other time, so that the rest gets its turn */
    cmd=0x4e; *p++=S.lost;
    while(S.in!=S.out && p+11<=m+3+PAYLOAD){
      change_t *c=&S.change[S.out%CHANGES]; p=two(p,c->id); *p++=c->len; p=copy(p,c->d,c->len);
      S.out++; }
    goto send; }
  if(!S.left) return;
  cmd=0x42;
  unsigned k=S.turn;                                   /* where the last message was full, the next one goes on */
  for(int i=0;i<SLOTS;i++,k++){ k%=SLOTS; slot_t *s=&S.slot[k];
    if(k>=S.n || !s->seen || s->since<(s->fresh?s->every:AGAIN)) continue;
    if(p+6+8>m+3+PAYLOAD) break;
    LOCK; p=copy(p,(uint8_t*)s,4); unsigned age=s->age/10; *p++=age>255?255:age; *p++=s->len; p=copy(p,s->d,s->len); s->fresh=0; s->since=0; UNLOCK; }
  S.turn=k;
  if(p==m+4) return;
send: m[0]=0x16; m[1]=cmd; m[2]=p-m-3; m[3]=FORMAT; stock_send(m); }

static void list(uint8_t *b,unsigned n){               /* b: the payload, n: its length; what is not right drops the message */
  if(n<3 || (n-3)%7) return;
  unsigned all=b[1], first=b[2]; uint8_t *e=b+n;
  if(all>SLOTS || first+(n-3)/7>all) return;
  for(uint8_t *q=b+3;q<e;q+=7){ uint32_t key=__builtin_bswap32(*(uint32_t*)q); if(key>0x7ff&&key!=ALL) return; }
  LOCK;
  uint8_t *q=b+3;
  for(slot_t *s=S.slot+first;q<e;s++){ uint8_t *to=(uint8_t*)s; int other=0; s->every=q[4];   /* another interval is not another message */
    for(int i=0;i<7;i++){ other|=to[i]^*q; to[i]=*q++; }
    if(other){ s->seen=s->fresh=0; s->since=255; S.dirty=1; } }
  S.n=all; UNLOCK; }

__attribute__((used,section(".h.cmd"))) void hook_cmd(uint8_t *b,int n){
  if(n>=7 && n==b[4]+7 && b[n-1]==0xaf && (uint8_t)stock_xor(b,n-2)==b[n-2]){
    if(b[2]==0x16 && (b[3]==0xc0||b[3]==0xc1)){        /* ours, understood or not */
      if(b[4]<2||b[5]!=FORMAT) return;
      if(b[3]==0xc1) list(b+5,b[4]);
      else if(b[4]==2) S.left=b[6]*10;
      return; }
    if(b[2]==0x13 && b[3]==0x59) S.hello=1; }
  stock_cmd(b,n); }
