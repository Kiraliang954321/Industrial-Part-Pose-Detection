// Six-axis supervised commissioning: manual position targets with continuous PWM.
// No autonomous motion. All axes released on STOP, error or expired heartbeat.
#include <Arduino.h>
#include <Servo.h>
#include <string.h>
struct Axis { uint8_t pin; uint16_t home, lo, hi; };
constexpr Axis axes[] = {{5,625,550,740},{11,1191,1066,1316},{6,983,858,1108},{8,1129,1004,1254},{12,1045,922,1167},{10,896,749,1044}};
constexpr uint8_t N=6;
constexpr uint16_t STEP=25;
constexpr uint32_t ARM_MS=2000, LEASE_MS=4000;
static Servo motors[N];
static uint16_t targets[N]={};
static uint8_t activeMask=0, cap=1, pendingAxis=0;
static uint16_t pendingUs=0;
static bool armed=false, heartbeat=false;
static uint32_t armedAt=0, pingAt=0;
static char line[32]; static uint8_t used=0; static bool discard=false;
static bool active(uint8_t i){return (activeMask & (1u<<i))!=0;}
static uint8_t countActive(){uint8_t count=0;for(uint8_t i=0;i<N;++i)if(active(i))++count;return count;}
static void releaseAxis(uint8_t i){
    if(motors[i].attached())motors[i].detach();
    digitalWrite(axes[i].pin,LOW);pinMode(axes[i].pin,OUTPUT);
    activeMask &= ~(1u<<i);targets[i]=0;
}
static void releaseAll(){
    for(uint8_t i=0;i<N;++i)releaseAxis(i);
    armed=false;heartbeat=false;cap=1;
}
static bool leaseOK(){return heartbeat && (uint32_t)(millis()-pingAt)<LEASE_MS;}
static void tick(){
    if(heartbeat && !leaseOK()){releaseAll();return;}
    if(armed && (uint32_t)(millis()-armedAt)>=ARM_MS)armed=false;
}
static void error(const __FlashStringHelper* msg){releaseAll();Serial.print(F("ERR "));Serial.println(msg);}
static bool parseArm(uint8_t &i,uint16_t &v){
    if((used!=9 && used!=10)||strncmp(line,"ARM ",4)||line[4]<'0'||line[4]>'5'||line[5]!=' ')return false;
    i=line[4]-'0';v=0;
    for(uint8_t j=6;j<used;++j){if(line[j]<'0'||line[j]>'9')return false;v=v*10+line[j]-'0';}
    return true;
}
static void status(){
    Serial.print(F("OK STATUS "));
    Serial.print(armed?F("ARMED"):(activeMask?F("HOLDING"):F("IDLE")));
    Serial.print(F(" LAST"));
    for(uint8_t i=0;i<N;++i){Serial.print(F(" "));Serial.print(targets[i]);}
    Serial.print(F(" MASK "));Serial.print(activeMask);
    Serial.print(F(" LIMIT "));Serial.println(cap);
}
static void respond(){
    tick();line[used]=0;
    if(!strcmp(line,"STOP")){releaseAll();Serial.println(F("OK STOP"));}
    else if(!strcmp(line,"INFO"))Serial.println(F("OK NANO_ARM_MANUAL V2 HOLD"));
    else if(!strcmp(line,"STATUS"))status();
    else if(!strcmp(line,"PING")){heartbeat=true;pingAt=millis();Serial.println(F("OK PING"));}
    else if(!strncmp(line,"LIMIT",5)){
        if(used!=7||line[5]!=' '||line[6]<'1'||line[6]>'6'){error(F("BAD_LIMIT"));return;}
        if(activeMask||armed||!leaseOK()){error(F("LIMIT_LOCKED"));return;}
        cap=line[6]-'0';Serial.print(F("OK LIMIT "));Serial.println(cap);
    }else if(!strncmp(line,"ARM",3)){
        if(armed){error(F("BUSY"));return;}
        uint8_t i;uint16_t v;
        if(!parseArm(i,v)){error(F("BAD_ARM"));return;}
        if(!leaseOK()){error(F("NO_LEASE"));return;}
        if(v<axes[i].lo||v>axes[i].hi){error(F("RANGE"));return;}
        if(!active(i)&&countActive()>=cap){error(F("HOLD_LIMIT"));return;}
        if(!active(i)&&v!=axes[i].home){error(F("FIRST_HOME"));return;}
        if(active(i)&&(v>targets[i]+STEP||v+STEP<targets[i])){error(F("STEP_LIMIT"));return;}
        pendingAxis=i;pendingUs=v;armedAt=millis();armed=true;
        Serial.print(F("OK ARM "));Serial.print(i);Serial.print(F(" "));Serial.println(v);
    }else if(!strcmp(line,"GO")){
        if(!armed||!leaseOK()){error(F("NOT_ARMED"));return;}
        armed=false;
        uint8_t i=pendingAxis;uint16_t v=pendingUs;
        motors[i].writeMicroseconds(v);
        if(!active(i))motors[i].attach(axes[i].pin);
        if(!motors[i].attached()){error(F("ATTACH"));return;}
        targets[i]=v;activeMask|=(1u<<i);
        Serial.print(F("OK GO "));Serial.print(i);Serial.print(F(" "));Serial.println(v);
    }else if(!strncmp(line,"RELEASE",7)){
        if(used!=9||line[7]!=' '||line[8]<'0'||line[8]>'5'||armed){error(F("BAD_RELEASE"));return;}
        uint8_t i=line[8]-'0';releaseAxis(i);
        Serial.print(F("OK RELEASE "));Serial.println(i);
    }else error(F("UNKNOWN_COMMAND"));
}
void setup(){releaseAll();Serial.begin(115200);Serial.println(F("READY NANO_ARM_MANUAL V2 IDLE"));}
void loop(){
    tick();
    while(Serial.available()>0){
        tick();int b=Serial.read();
        if(b=='\r')continue;
        if(b=='\n'){if(discard)error(F("BAD_LINE"));else if(used)respond();used=0;discard=false;}
        else if(!discard){if(used<sizeof(line)-1&&b>=32&&b<=126)line[used++]=char(b);else{discard=true;releaseAll();}}
    }
}
