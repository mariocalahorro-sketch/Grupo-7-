/* [V3] TEST UNITARIO DE COMUNICACION - MODULOS LORA
   Sirve para comprobar que los dos modulos de radio se hablan EN LOS DOS SENTIDOS,
   sin sensores, sin servo y sin Python. Solo se prueba la comunicacion.

   Como funciona:
     - Una placa hace de EMISOR: cada 3 segundos envia "PING:numero" y espera la respuesta.
     - La otra placa hace de RECEPTOR: cuando le llega "PING:numero" contesta "PONG:numero".
     - Si al emisor le llega el PONG con el mismo numero, la ida y la vuelta han funcionado.

   Como usarlo:
     1. Carga este programa en la placa de TIERRA con   const bool EMISOR = true;
     2. Cambia esa linea a   const bool EMISOR = false;   y cargalo en la placa del SATELITE.
     3. Abre el Monitor Serie de la placa de tierra a 9600 y lee lo que escribe.
     4. En la placa del satelite no hace falta monitor: el LED de la placa (pin 13)
        parpadea cada vez que le llega un PING.

   Que significa cada resultado (en el Monitor Serie del emisor):
     "OK"                            -> el mensaje ha ido y ha vuelto: los dos modulos funcionan
     "FALLO: sin respuesta"          -> el PING no ha llegado o el PONG no ha vuelto
         - si el LED del receptor SI parpadea: la ida funciona y falla la vuelta
         - si el LED del receptor NO parpadea: falla la ida (o el receptor no tiene este programa)
     "Ha llegado algo que no se esperaba" -> llegan datos pero estropeados (frecuencia de otro
                                             grupo, velocidad distinta o cable flojo)

   Pines (los mismos que en el proyecto): modulo en los pines 10 (RX) y 11 (TX) */
#include <SoftwareSerial.h>
SoftwareSerial mySerial(10, 11); //RX, TX

const bool EMISOR = true;   //true = esta placa envia los PING. false = esta placa contesta

const int led = 13;                        //LED que viene en la placa
const unsigned long intervaloPing = 3000;  //un PING cada 3 segundos (la radio es lenta: no bajar de 2 s)
unsigned long ultimoPing = 0;              //cuando se envio el ultimo PING
int numero = 0;                            //numero del ultimo PING enviado
int recibidos = 0;                         //cuantas respuestas correctas han llegado
bool esperando = false;                    //true = todavia no ha llegado la respuesta del ultimo PING

//setup: se ejecuta una vez al encender. Prepara las comunicaciones y el LED
//parametros: ninguno.  resultado: ninguno
void setup() {
  Serial.begin(9600);
  mySerial.begin(9600);
  pinMode(led, OUTPUT);
  if (EMISOR){
    Serial.println("TEST LORA - EMISOR. Envia un PING cada 3 segundos.");
  }else{
    Serial.println("TEST LORA - RECEPTOR. Contesta a cada PING que llega.");
  }
}

//parpadear: enciende el LED de la placa 200 ms
//parametros: ninguno.  resultado: ninguno
void parpadear(){
  digitalWrite(led, HIGH);
  delay(200);
  digitalWrite(led, LOW);
}

//loop: se repite sin parar. El emisor envia PING y comprueba las respuestas;
//      el receptor contesta PONG a cada PING
//parametros: ninguno.  resultado: ninguno
void loop() {
  if (EMISOR){
    //cada 3 segundos se envia un PING nuevo
    if (millis() - ultimoPing >= intervaloPing){
      if (esperando){
        //ha pasado todo el tiempo y la respuesta del PING anterior no ha llegado
        Serial.println("  FALLO: sin respuesta");
      }
      if (numero > 0){
        Serial.print("  Respuestas correctas: ");
        Serial.print(recibidos);
        Serial.print(" de ");
        Serial.println(numero);
      }
      numero = numero + 1;
      ultimoPing = millis();
      esperando = true;
      mySerial.println(String("PING:") + String(numero));
      Serial.print("Enviado PING:");
      Serial.println(numero);
    }

    //se mira si ha llegado la respuesta
    if (mySerial.available()){
      String linea = mySerial.readStringUntil('\n');
      linea.trim();                                   //quita el \r
      if (esperando && linea == String("PONG:") + String(numero)){
        esperando = false;
        recibidos = recibidos + 1;
        Serial.print("  OK: ha vuelto en ");
        Serial.print(millis() - ultimoPing);          //tiempo de ida y vuelta
        Serial.println(" ms");
        parpadear();
      }else{
        Serial.print("  Ha llegado algo que no se esperaba: [");
        Serial.print(linea);
        Serial.println("]");
      }
    }

  }else{
    //RECEPTOR: cuando llega un PING se contesta con un PONG con el mismo numero
    if (mySerial.available()){
      String linea = mySerial.readStringUntil('\n');
      linea.trim();                                   //quita el \r
      if (linea.startsWith("PING:")){
        delay(100);                                   //pequena espera: la radio no puede enviar y recibir a la vez
        mySerial.println(String("PONG:") + linea.substring(5));   //substring(5) = el numero que va detras de "PING:"
        Serial.print("Recibido ");
        Serial.print(linea);
        Serial.println(" -> contestado");
        parpadear();
      }else{
        Serial.print("Ha llegado algo que no se esperaba: [");
        Serial.print(linea);
        Serial.println("]");
      }
    }
  }
}
