/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright (C) 2026 Yoni Gozman
 *
 * Car data for the P2000, BMW CIC v3.8 (build 08): passes on the CAN messages Linux asks for, as they are,
 * over the serial link there already is. It knows nothing of what they mean. PROTOCOL.md has the format.
 * It sends on the car's bus in one case only: if Linux asks one unit for its fault codes, or to clear them. The
 * requests are fixed here; Linux names the unit and which of the two, never the bytes. Clearing needs the engine at
 * a standstill, neither goes out while another tester is at work. If Linux asks, single buttons are shown to the CIC as
 * not pressed while our picture is on the screen; that ends by itself within 10 s. If Linux asks, the front or the rear
 * camera shows, for 5 s at most; the vendor's own code does the switching. Own code and data only; the stock functions are
 * called at their v3.8 addresses.
 *
 * Linux -> MCU  16/C1  format, slots in all, first slot, then for each: key (4), interval (1), mask (1), value (1)
 * Linux -> MCU  16/C0  format, for how many seconds (0 stops it)
 * Linux -> MCU  16/C2  format, rules in all, first rule, then for each: key (4), byte and what to do (1), mask (1), at rest (1)
 * Linux -> MCU  16/C3  format, for how many seconds, 10 at most (0 stops it)
 * Linux -> MCU  16/C4  format, unit, job (1 read the fault codes, 2 clear them)
 * Linux -> MCU  16/C5  format, camera (1 rear, 2 front), for how many seconds, 5 at most (0 stops it), the round it is for
 * MCU -> Linux  16/41  what this application can do, once after each 13/59 (Linux says it is ready)
 * MCU -> Linux  16/42  format, then up to four of: key (4), age in s (1), length (1), bytes (length)
 * MCU -> Linux  16/43  format, rules, one bit for each that is down, how often each was pressed (1 each)
 * MCU -> Linux  16/44  format, unit, job, result, then up to six of the unit's own messages, 8 bytes each
 * MCU -> Linux  16/45  format, camera on the screen, the one without Linux's wish, round,
 *                       gear (1 reverse, 2 drive, 0 any other or not known) */
#include <stdint.h>
typedef struct { uint32_t id, ext; uint8_t ide, rtr, dlc, d[8], fmi; } frame_t;
/* On a word boundary, as the stock interrupts have it. Its bytes are not: words read from d rely on the chip allowing
 * that, which the stock handlers do as well (they read d the same way). */
#define F(a,t) ((t)((a)|1))
#define stock_rx     F(0x08006b18, void(*)(frame_t*))
#define stock_rx2    F(0x08006f7a, void(*)(frame_t*))
#define stock_init   F(0x080070d6, void(*)(void))
#define stock_events F(0x08005fa4, void(*)(void))
#define stock_cmd    F(0x0800618c, void(*)(uint8_t*,int))
#define stock_send   F(0x080060d4, int(*)(uint8_t*))
#define stock_xor    F(0x080060b4, uint32_t(*)(uint8_t*,uint32_t))
#define stock_can    F(0x0800aaac, int(*)(uint32_t,frame_t*))   /* one try; 4: all three mailboxes are taken */
#define stock_show   F(0x0800f72e, void(*)(void))               /* supply, camera and picture follow VIEW */
#define stock_leave  F(0x0800f8b2, void(*)(void))               /* a press of the controller ends a camera's picture */
#define CAR     0x40006400
#define TX_BUSY (*(volatile uint8_t*)(0x200026c8+0xfc))
#define READY   (*(volatile uint8_t*)0x20000010)
#define TICK50  (*(volatile uint8_t*)0x2000000d)   /* 2 ms count the main loop resets at 50 */
#define OURS    (*(volatile uint32_t*)0x4001100c&1<<7)   /* PC7: our picture is on the screen, not the car's */
#define GEAR    (*(volatile uint8_t*)0x2000259a)   /* 1 reverse, 2 drive, else 0, as the vendor's code has it */
#define VIEW    (*(volatile uint8_t*)0x2000259b)   /* the camera the vendor's code wants: none, REAR or FRONT */
#define LOCK    __asm__ volatile("cpsid i":::"memory")
#define UNLOCK  __asm__ volatile("cpsie i":::"memory")
enum { FORMAT=2, MINOR=4, BUILD=8, SLOTS=32, RULES=8, HOLD=0x80, LONGEST=10, LOOK=5, BUSES=2,
  PAYLOAD=57,        /* the stock send buffer has 64 bytes; 7 of them are the frame's own */
  AGAIN=50 };        /* what does not come any more is told again this often, in 0.1 s, with its age */
enum { TESTER=0x6f1, CONTROLLER=0x267, READ=1, CLEAR=2, PARTS=64,     /* a power of two; the longest answer has 43 parts */
  SENT=0, REFUSED, RUNNING, OTHER, UNSENT };       /* the result in 16/44 */
/* What counts down, in 0.1 s: messages are passed on; buttons are held back; another tester was heard; the engine is known
 * to stand still; the unit that was asked is listened to; the camera Linux asked for shows. */
enum { LEFT, HIDING, AWAY, STILL, OPEN, CAMERA, TIMES };
enum { REAR=1, FRONT };
/* A message Linux asked for; behind those, the rules for buttons, which use the second names. The first seven bytes are
 * as they come in 16/C1 and 16/C2, so the key is the other way round than a number here. */
typedef struct { uint32_t key;
  union { uint8_t every, at; };                    /* at: which byte, and HOLD */
  uint8_t mask;
  union { uint8_t value, rest; };                  /* rest: the bits of mask when the button is not pressed */
  union { uint8_t seen, down; };
  union { uint8_t fresh, count; };
  uint8_t len; uint8_t d[8]; uint32_t age, since, spare; } slot_t;   /* in 0.1 s: since it was heard, since it was told */
enum { UP, PASSED, HELD, COUNTED };                 /* down: a press is one of these from its start to its end */
enum { NOTHING, GO_ON };                            /* send: what waits for a mailbox; then the jobs, from READ+GO_ON on */
/* Small things first: the shortest instructions only reach those. Interrupts change some of it. In the main loop either
 * they are off, or a value is read or written once; every call of a stock function makes the compiler read again. */
typedef struct { uint8_t unit, job, result, say, send, in, out, tell, last, hello, due, turn, n[2],
  view, own, shown, round, gear, watch, look; uint16_t time[TIMES];
  uint8_t m[3+PAYLOAD]; frame_t ask; uint8_t part[PARTS][8]; slot_t slot[SLOTS+RULES]; } state_t;
#define S (*(state_t*)0x20004000)                  /* above the stock stack top 0x20003ff8 */
_Static_assert(sizeof(state_t)<=0x800,"test_image.py fills only so much of it with rubbish");
#define SMALL __attribute__((noinline))           /* where it makes the whole smaller */

__attribute__((used,section(".h.init"))) void hook_init(void){
  for(volatile uint32_t *p=(volatile uint32_t*)&S;p<(volatile uint32_t*)(&S+1);) *p++=0;
  S.ask.id=TESTER; S.ask.dlc=8;
  stock_init(); }

static SMALL uint8_t *copy(uint8_t *to,const uint8_t *from,int n){ while(n--) *to++=*from++; return to; }

/* In the CAN interrupts, before the stock handler. The key has the bus and the kind of id in it, so what is compared with
 * a plain number is a message of the car with an 11 bit id; and the two interrupts never write the same slot. */
static SMALL void heard(frame_t *f,uint32_t bus,void(*stock)(frame_t*)){
  unsigned n=f->dlc; if(f->rtr||n>8) goto out;
  uint32_t key=(f->ide?0x80000000|f->ext:f->id)|bus;
  if((key&~(1<<29))==TESTER){ S.time[AWAY]=1200; S.time[OPEN]=0; }   /* and what we had open is over: the answers are its own now */
  /* What fault codes need: does the engine stand still, and the answer of the unit that was asked. */
  if(key==0x0aa&&n>=6) S.time[STILL]=f->d[4]|f->d[5]?0:10;
  if(key==0x600+S.unit&&S.time[OPEN]&&n>=2&&f->d[0]==0xf1&&(uint8_t)(S.in-S.out)<PARTS){  /* full: the numbers of the parts show the gap */
    uint8_t *p=S.part[S.in++%PARTS]; __builtin_memcpy(p,f->d,8); p[0]=n;
    S.time[OPEN]=50; if(p[1]>>4==1) S.send=GO_ON; }
  /* The controller's buttons: byte 3 is 1 pressed, 2 held, 0 let go; the button itself stays in byte 5, which is 0 for a
   * tilt or a push of the knob. */
  int knob=key==CONTROLLER, state=f->d[3]&15;
  key=__builtin_bswap32(key);
  for(slot_t *s=S.slot,*e=s+SLOTS+S.n[1];s<e;s++){
    if(s->key!=key) continue;
    int mask=s->mask, rest=s->rest;
    if(s<S.slot+SLOTS){
      if(knob&&(state!=1||!OURS)) continue;        /* Linux hears of presses only, and of none that is for the CIC's menus */
      if(mask && (!n || (f->d[0]&mask)!=rest)) continue;
      __builtin_memcpy(s->d,f->d,8);
      s->len=n; s->age=0; s->seen=s->fresh=1; continue; }
    /* A button of the car, on its way to the CIC: counted, and shown as not pressed if Linux asked for that. */
    unsigned i=s->at&7; if(i>=n) continue;
    int now=s->down, v=f->d[i];
    if((v&mask)==rest||(knob&&!state)) now=UP;
    else if(!now){
      now=!S.time[HIDING]?PASSED : !(s->at&HOLD)?COUNTED : READY==1&&OURS?HELD : PASSED;
      if(now!=PASSED) s->count++; }
    if(s->down!=now){ s->down=now; S.tell=1; }
    if(now==HELD){ if(knob) f->d[3]=0; else f->d[i]=v^(v&mask)^rest; } }   /* as the vendor's code does it with Back */
  out: stock(f); }
__attribute__((used,section(".h.rx"))) void hook_rx(frame_t *f){ heard(f,0,stock_rx); }
__attribute__((used,section(".h.rx2"))) void hook_rx2(frame_t *f){ heard(f,1<<29,stock_rx2); }

/* The camera Linux asks for. The vendor's own view is never changed: only its code that works the supply, the choice of
 * camera and the picture, every 0.1 s, is shown another one while it runs. So reverse, its end and the time a view stays
 * go on underneath, and are what is left when Linux stops. Each new round makes an earlier wish void: reverse always
 * starts with the rear camera, and a press that leaves the camera leaves it. */
static SMALL void over(void){ S.time[CAMERA]=0; S.round++; S.look=1; }
__attribute__((used,section(".h.show"))) void hook_show(void){
  LOCK;                                            /* the press below comes in an interrupt */
  int own=VIEW, show=own, gear=GEAR;
  if(own!=S.own){ S.look=1; if(own==REAR) over(); }
  if(S.time[CAMERA]) show=S.view;
  if(show!=S.shown||gear!=S.gear) S.look=1;
  S.own=own; S.shown=show; S.gear=gear;
  VIEW=show; stock_show(); VIEW=own; UNLOCK; }
__attribute__((used,section(".h.leave"))) void hook_leave(void){ over(); stock_leave(); }

/* once per main loop turn */
__attribute__((used,section(".h.main"))) void hook_main(void){
  stock_events();
  int t=TICK50, last=S.last; S.last=t;
  if(t<last){                                      /* the counter went round: 100 ms passed */
    LOCK; for(slot_t *s=S.slot;s<S.slot+SLOTS;s++){ s->age++; s->since++; }
    for(uint16_t *p=S.time;p<S.time+TIMES;p++) if(*p) --*p;
    S.due=1; UNLOCK; }
  int is=S.send;
  if(is){                                          /* to the unit; it waits while no mailbox is free */
    static const uint8_t say[3][7]={{0x30},{4,0x18,2,0xff,0xff},{3,0x14,0xff,0xff}};
    int gone=1;
    S.ask.d[0]=S.unit; copy(S.ask.d+1,say[is-1],7);
    LOCK;                                          /* what allows it is looked at with nothing in between */
    if(!S.time[OPEN]||(is==CLEAR+GO_ON&&!S.time[STILL])) S.result=UNSENT;
    else if((gone=stock_can(CAR,&S.ask)!=4)) S.time[OPEN]=50;
    UNLOCK;
    if(gone){ S.send=NOTHING; if(is!=GO_ON) S.say=1; } }
  if(READY!=1||TX_BUSY) return;                    /* never wait for the serial line */
  uint8_t *m=S.m, *p=m+4; int cmd;
  if(S.hello){ static const uint8_t h[18]={0x16,0x41,15,FORMAT,MINOR,BUILD>>8,BUILD&255,SLOTS,BUSES,0,7,'b','m','w','-','c','i','c'};
    S.hello=S.watch=0; stock_send((uint8_t*)h); return; }
  if(S.time[HIDING]&&S.tell){ int n=S.n[1], bits=0; cmd=0x43; p=m+6;
    LOCK; S.tell=0; for(int i=0;i<n;i++){ bits|=(S.slot[SLOTS+i].down>=HELD)<<i; *p++=S.slot[SLOTS+i].count; } UNLOCK;
    m[4]=n; m[5]=bits; }
  else if(S.watch&&S.look){ cmd=0x45; S.look=0; *p++=S.shown; *p++=S.own; *p++=S.round; *p++=S.gear; }
  else if(S.say||S.in!=S.out){ cmd=0x44; p=copy(p,&S.unit,3);
    if(S.say) S.say=0;                             /* the result by itself, and first */
    else do p=copy(p,S.part[S.out++%PARTS],8); while(S.in!=S.out&&p<m+7+48); }
  else {
    if(!S.time[LEFT]||!S.due) return;
    S.due=0; cmd=0x42;
    int k=S.turn;                                  /* where the last frame was full, the next one goes on */
    for(int n=0;n<SLOTS;n++,k++){ k%=SLOTS; slot_t *s=&S.slot[k];
      if(k>=S.n[0] || !s->seen || s->since<(s->fresh?s->every:AGAIN)) continue;
      if(p+6+8>m+3+PAYLOAD) break;
      LOCK; p=copy(p,(uint8_t*)s,4); unsigned age=s->age/10; *p++=age>255?255:age; *p++=s->len; p=copy(p,s->d,s->len); s->fresh=0; s->since=0; UNLOCK; }
    S.turn=k;
    if(p==m+4) return; }
  m[0]=0x16; m[1]=cmd; m[2]=p-m-3; m[3]=FORMAT; stock_send(m); }

/* Never held back: what the vendor's code or the CIC needs to run (ignition, gear, reverse, sleep, knob, the car's
 * type and number), the warnings, and from 480 on network management and diagnosis. Each as the step from the one before:
 * 0c8 130 1b8 1c2 1d2 1f6 1f7 21a 24a 264 273 302 31d 336 365 36d 380 388 3af 3f9 */
static const uint8_t never[]={0xc8,0x68,0x88,0x0a,0x10,0x24,0x01,0x23,0x30,0x1a,0x0f,0x8f,0x1b,0x19,0x2f,0x08,0x13,0x08,0x27,0x4a};
/* Of 267 only the buttons in byte 5, and not Menu (1) or Back (2): Menu always leads to the car's picture, and the knob
 * and its tilts always work. */
static void list(uint8_t *b,unsigned n,int rules){  /* b: the payload, n: its length; what is not right drops the frame */
  unsigned all=b[1], first=b[2], here=(n-3)/7;
  slot_t *s=S.slot, *end=s+SLOTS; if(rules){ s=end; end+=RULES; }
  if(here*7+3!=n || first+here>all || s+all>end) return;
  uint8_t *q=b+3, *stop=b+n;
  if(rules) for(;q<stop;q+=7){                      /* rules are all looked at before one is taken */
    int key=q[2]<<8|q[3];
    if(q[0] || q[1] || key>=0x480 || (q[4]&~(HOLD|7)) || !q[5] || (q[6]&~q[5])) return;
    if(key==CONTROLLER && (q[4]!=(HOLD|5) || (q[5]&3) || q[6])) return;
    for(unsigned i=0;i<sizeof never;i++) if(!(key-=never[i])) return; }
  LOCK; slot_t *t=s+first;
  for(q=b+3;q<stop;t++){ uint8_t *to=(uint8_t*)t; int other=0; if(!rules) t->every=q[4];    /* another interval is not another message */
    for(int i=0;i<7;i++){ int v=*q++; other|=to[i]^v; to[i]=v; }
    if(other){ t->seen=t->fresh=0; t->since=255; } }
  for(t=s+all;t<end;t++) t->seen=0;                /* those beyond a shorter list are left as they are, but forget */
  S.n[rules]=all; S.tell|=rules; UNLOCK; }

/* One unit at a time, and what goes out is fixed above. Not to: the groups (from DF on, and those that several units
 * hear), the CIC (63), which is on the other bus. The airbag unit (01) is only read. */
static void codes(int unit,int job){
  int why=SENT, send=0, open=0;
  LOCK;
  if(job<READ||job>CLEAR||unit>=0xdf||unit==0x63||(job==CLEAR&&unit==1)) why=REFUSED;
  else if(S.time[AWAY]) why=OTHER;
  else if(job==CLEAR&&!S.time[STILL]) why=RUNNING;
  else { send=job+GO_ON; open=10; }
  S.unit=unit; S.job=job; S.result=S.say=why; S.in=S.out; S.send=send; S.time[OPEN]=open; UNLOCK; }

/* Each is answered with what shows, a wish of an earlier round too: that is how Linux learns the round. */
static void camera(int view,int t,int round){
  if(view>FRONT||t>LOOK||(t&&!view)) return;
  LOCK; if(!t||round==S.round){ S.view=view; S.time[CAMERA]=t*10; }
  S.watch=S.look=1; UNLOCK; }

__attribute__((used,section(".h.cmd"))) void hook_cmd(uint8_t *b,int n){
  if(n==b[4]+7 && b[n-1]==0xaf && (uint8_t)stock_xor(b,n-2)==b[n-2]){
    int cmd=b[3]-0xc0;
    if(b[2]==0x16 && (unsigned)cmd<=5){             /* ours, understood or not */
      if(b[5]!=FORMAT) return;
      if(cmd==1||cmd==2){ list(b+5,b[4],cmd-1); return; }
      if(cmd==4){ if(b[4]==3) codes(b[6],b[7]); return; }
      if(cmd==5){ if(b[4]==4) camera(b[6],b[7],b[8]); return; }
      if(b[4]!=2) return;
      int t=b[6]*10;
      if(!cmd) S.time[LEFT]=t;
      else if(t<=LONGEST*10){ if(!S.time[HIDING]) S.tell=1; S.time[HIDING]=t; }
      return; }
    if(b[2]==0x13 && b[3]==0x59 && b[4]==2) S.hello=1; }
  stock_cmd(b,n); }
