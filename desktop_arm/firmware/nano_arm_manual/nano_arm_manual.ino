// Unified six-axis manual commissioning. No automatic or simultaneous motion.
#include <Arduino.h>
#include <Servo.h>
#include <string.h>
struct Axis { uint8_t pin; uint16_t home, lo, hi; };
constexpr Axis axes[] = {{5,625,550,740},{11,1191,1066,1316},{6,983,858,1108},{8,1129,1004,1254},{12,1045,922,1167},{10,896,749,1044}};
constexpr uint8_t N=6;
constexpr uint16_t STEP=25;
constexpr uint32_t ARM_MS=5000, BURST_MS=300;
enum class State : uint8_t { Idle, Armed, Pulsing };
static Servo actuator;
static State state=State::Idle;
static uint32_t started=0;
static uint8_t pendingAxis=0;
static uint16_t pendingUs=0,last[N]={};
static char line[32]; static uint8_t used=0; static bool discard=false;
static void stopOutput(){
    if(actuator.attached())actuator.detach();
    for(uint8_t i=0;i<N;++i){digitalWrite(axes[i].pin,LOW);pinMode(axes[i].pin,OUTPUT);}
    state=State::Idle;
}
static void tick(){
    uint32_t age=millis()-started;
    if((state==State::Armed && age>=ARM_MS)||(state==State::Pulsing && age>=BURST_MS))stopOutput();
}
static void error(const __FlashStringHelper* msg){stopOutput();Serial.print(F("ERR "));Serial.println(msg);}
static bool parseArm(uint8_t &i,uint16_t &v){
    if((used!=9 && used!=10)||strncmp(line,"ARM ",4)||line[4]<'0'||line[4]>'5'||line[5]!=' ')return false;
    i=line[4]-'0';v=0;
    for(uint8_t j=6;j<used;++j){if(line[j]<'0'||line[j]>'9')return false;v=v*10+line[j]-'0';}
    return true;
}
static void status(){
    Serial.print(F("OK STATUS "));
    if(state==State::Idle)Serial.print(F("IDLE"));
    else if(state==State::Armed)Serial.print(F("ARMED"));
    else Serial.print(F("PULSING"));
    Serial.print(F(" LAST"));
    for(uint8_t i=0;i<N;++i){Serial.print(F(" "));Serial.print(last[i]);}
    Serial.print(F(" ATTACHED "));Serial.println(actuator.attached()?1:0);
}
static void respond(){
    tick();line[used]=0;
    if(!strcmp(line,"STOP")){stopOutput();Serial.println(F("OK STOP"));}
    else if(!strcmp(line,"INFO"))Serial.println(F("OK NANO_ARM_MANUAL V1 SIX_AXIS"));
    else if(!strcmp(line,"STATUS"))status();
    else if(!strncmp(line,"ARM",3)){
        if(state!=State::Idle){error(F("BUSY"));return;}
        uint8_t i;uint16_t v;
        if(!parseArm(i,v)){error(F("BAD_ARM"));return;}
        if(v<axes[i].lo||v>axes[i].hi){error(F("RANGE"));return;}
        if(!last[i]&&v!=axes[i].home){error(F("FIRST_HOME"));return;}
        if(last[i]&&(v>last[i]+STEP||v+STEP<last[i])){error(F("STEP_LIMIT"));return;}
        pendingAxis=i;pendingUs=v;started=millis();state=State::Armed;
        Serial.print(F("OK ARM "));Serial.print(i);Serial.print(F(" "));Serial.println(v);
    }else if(!strcmp(line,"GO")){
        if(state!=State::Armed){error(F("NOT_ARMED"));return;}
        // Preload before attach so the library's default pulse is never intentional.
        actuator.writeMicroseconds(pendingUs);
        started=millis();actuator.attach(axes[pendingAxis].pin);
        if(!actuator.attached()){error(F("ATTACH"));return;}
        last[pendingAxis]=pendingUs;state=State::Pulsing;
        Serial.print(F("OK GO "));Serial.print(pendingAxis);Serial.print(F(" "));Serial.println(pendingUs);
    }else error(F("UNKNOWN_COMMAND"));
}
void setup(){stopOutput();Serial.begin(115200);Serial.println(F("READY NANO_ARM_MANUAL V1 IDLE"));}
void loop(){
    tick();
    while(Serial.available()>0){
        tick();int b=Serial.read();
        if(b=='\r')continue;
        if(b=='\n'){if(discard)error(F("BAD_LINE"));else if(used)respond();used=0;discard=false;}
        else if(!discard){
            if(used<sizeof(line)-1&&b>=32&&b<=126)line[used++]=char(b);
            else{discard=true;stopOutput();}
        }
    }
}
